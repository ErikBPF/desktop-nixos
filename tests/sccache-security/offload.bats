#!/usr/bin/env bats

setup() {
  export XDG_RUNTIME_DIR="$BATS_TEST_TMPDIR" SCCACHE_CONF="$BATS_TEST_TMPDIR/config"
  export PATH="$BATS_TEST_TMPDIR:$PATH" SCCACHE_WEBDAV_ENDPOINT=http://localhost:4321/
  unset RUSTC_BOOTSTRAP NIX_HARDENING_ENABLE NIX_HARDENING_DISABLE SOURCE_DATE_EPOCH CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH GCC_EXEC_PREFIX COMPILER_PATH LIBRARY_PATH
  export SECRET_CANARY=private OFFLOAD_WRAPPER=/wrapper/bin/sccache
  script="$BATS_TEST_DIRNAME/../../modules/services/_cargo-offload.sh"
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
[[ $1 == --dist-status && -z ${SECRET_CANARY:-} ]] || exit 1
cat "$SCCACHE_CONF"
SCRIPT
  cat >"$BATS_TEST_TMPDIR/cargo" <<'SCRIPT'
#!/usr/bin/env bash
[[ -z ${SECRET_CANARY:-} && $SCCACHE_WEBDAV_DISABLE_CREATE_DIR == true ]] || exit 1
echo "$RUSTC_WRAPPER $CARGO_INCREMENTAL $CARGO_BUILD_JOBS $SCCACHE_SERVER_UDS $*"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR"/{cargo,sccache}
}

@test "reject missing credentials and an empty pool before starting Cargo" {
  run bash -euo pipefail "$script" offload build
  [ "$status" -ne 0 ]
  [[ $output == *"Cannot read"* ]]
  echo '{"SchedulerStatus":["url",{"num_servers":0}]}' >"$SCCACHE_CONF"
  run bash -euo pipefail "$script" offload build
  [ "$status" -ne 0 ]
  [[ $output == *"No sccache workers"* ]]
}

@test "isolate compiler environment and forward Cargo arguments" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  run bash -euo pipefail "$script" offload test --workspace
  [ "$status" -eq 0 ]
  [ "$output" = "/wrapper/bin/sccache 0 4 $XDG_RUNTIME_DIR/sccache-offload.sock test --workspace" ]
}

@test "the compiler keeps Cargo metadata and drops arbitrary session variables" {
  touch "$SCCACHE_CONF"
  ln -s "$(command -v bash)" "$BATS_TEST_TMPDIR/rustc"
  export CARGO_PKG_NAME=example CARGO_REGISTRIES_PRIVATE_TOKEN=canary CARGO_PKG_TOKEN=canary
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
[[ -z ${SECRET_CANARY:-} && -z ${CARGO_REGISTRIES_PRIVATE_TOKEN:-} && -z ${CARGO_PKG_TOKEN:-} ]] || exit 1
echo "$SCCACHE_SERVER_UDS $CARGO_PKG_NAME $*"
SCRIPT
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc --crate-name example
  [ "$status" -eq 0 ]
  [ "$output" = "$XDG_RUNTIME_DIR/sccache-offload.sock example rustc --crate-name example" ]
}

@test "without enrollment the default wrapper runs the compiler locally" {
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" echo local
  [ "$status" -eq 0 ]
  [ "$output" = local ]
}

native_fixture() {
  local gcc
  gcc=$(realpath "$(command -v cc)")
  root=${gcc%/bin/gcc}
  [[ $root == /nix/store/*-gcc-wrapper-* ]]
  echo "fake-client-config" >"$SCCACHE_CONF"
  echo "test compiler" >"$BATS_TEST_TMPDIR/wrapper"
  cat >"$BATS_TEST_TMPDIR/nix-store" <<'SCRIPT'
#!/usr/bin/env bash
echo "$3" >>"$XDG_RUNTIME_DIR/queries"
echo "$XDG_RUNTIME_DIR/wrapper"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/nix-store"
}

@test "cc and c++ share a closure archive and temporary credentials stay outside it" {
  native_fixture
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
set -eu
grep -q 'type = "path_override"' "$SCCACHE_CONF"
grep -Fq '/bin/c++"' "$SCCACHE_CONF"
grep -Fq '/bin/cc"' "$SCCACHE_CONF"
[[ $SCCACHE_SERVER_UDS == */sccache-cc-*.sock ]]
SCRIPT
  for name in cc c++; do
    run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$root/bin/$name" -c example.c
    [ "$status" -eq 0 ]
  done
  [ "$(cat "$BATS_TEST_TMPDIR/queries")" = "$root" ]
  [ "$(tar -xOzf "$XDG_RUNTIME_DIR"/kepler-cc-*/toolchain.tar.gz)" = "test compiler" ]
  [ -z "$(find "$XDG_RUNTIME_DIR" -name 'client*.toml')" ]
}

@test "keep build-script rustc-env inputs local and intact" {
  touch "$SCCACHE_CONF"
  export OUT_DIR="$BATS_TEST_TMPDIR/build/out" GENERATED_SUFFIX=fixture
  mkdir -p "$OUT_DIR"
  cat >"$BATS_TEST_TMPDIR/rustc" <<'SCRIPT'
#!/usr/bin/env bash
echo "$GENERATED_SUFFIX"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/rustc"
  for prefix in cargo: cargo::; do
    echo "${prefix}rustc-env=GENERATED_SUFFIX=fixture" >"$OUT_DIR/../output"
    run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc --crate-name example
    [ "$output" = fixture ]
  done
}

@test "a nested workspace wrapper receives generated settings" {
  touch "$SCCACHE_CONF"
  export OUT_DIR="$BATS_TEST_TMPDIR/build/out" GENERATED_SUFFIX=nested
  mkdir -p "$OUT_DIR"
  echo 'cargo::rustc-env=GENERATED_SUFFIX=nested' >"$OUT_DIR/../output"
  printf '%s\n' '#!/usr/bin/env bash' 'exec "$@"' >"$BATS_TEST_TMPDIR/workspace"
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$GENERATED_SUFFIX $*"' >"$BATS_TEST_TMPDIR/rustc"
  chmod +x "$BATS_TEST_TMPDIR"/{workspace,rustc}
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" workspace rustc --crate-name example
  [ "$output" = "nested --crate-name example" ]
}

@test "profile symlinks preserve the cc alias inside the store" {
  native_fixture
  ln -s "$root/bin/gcc" "$BATS_TEST_TMPDIR/cc"
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
echo "$1"
SCRIPT
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$BATS_TEST_TMPDIR/cc" -c example.c
  [ "$status" -eq 0 ]
  [ "${lines[-1]}" = "$root/bin/cc" ]
}

@test "every compiling client can start a replacement daemon with its own override" {
  native_fixture
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
set -eu
# Simulate the daemon disappearing immediately after any status probe.
if [[ $1 == --dist-status ]]; then exit 0; fi
grep -Fq "compiler_executable = \"$1\"" "$SCCACHE_CONF"
[[ $(stat -c %a "$SCCACHE_CONF") == 600 ]]
echo "$SCCACHE_CONF" >>"${SCCACHE_SERVER_UDS%/*}/clients"
exit "$2"
SCRIPT
  for code in 0 17; do
    run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$root/bin/cc" "$code"
    [ "$status" -eq "$code" ]
    [ ! -e "$(tail -1 "$XDG_RUNTIME_DIR/clients")" ]
  done
  [ "$(sort -u "$XDG_RUNTIME_DIR/clients" | wc -l)" -eq 2 ]
}

@test "a harness-free integration test retains the package binary path" {
  touch "$SCCACHE_CONF"
  cat >"$BATS_TEST_TMPDIR/rustc" <<'SCRIPT'
#!/usr/bin/env bash
printenv CARGO_BIN_EXE_my-app
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/rustc"
  run env "CARGO_BIN_EXE_my-app=/bin/my-app" bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc --crate-type bin
  [ "$status" -eq 0 ]
  [ "$output" = /bin/my-app ]
}

@test "a failed store query publishes no archive and runs the original compiler" {
  native_fixture
  echo 'exit 1' >>"$BATS_TEST_TMPDIR/nix-store"
  echo 'int answer(void) { return 42; }' >"$BATS_TEST_TMPDIR/example.c"
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$root/bin/cc" -c "$BATS_TEST_TMPDIR/example.c" -o "$BATS_TEST_TMPDIR/example.o"
  [ "$status" -eq 0 ]
  [ -s "$BATS_TEST_TMPDIR/example.o" ]
  [ "$(cat "$BATS_TEST_TMPDIR/queries")" = "$root" ]
  [ -z "$(find "$XDG_RUNTIME_DIR" -name 'toolchain.tar.gz' -o -name archive.tmp)" ]
}

@test "a library-only harness-free test keeps its temporary directory" {
  touch "$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'printenv CARGO_TARGET_TMPDIR' >"$BATS_TEST_TMPDIR/rustc"
  chmod +x "$BATS_TEST_TMPDIR/rustc"
  run env CARGO_TARGET_TMPDIR="$BATS_TEST_TMPDIR/target/tmp" bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc --crate-type bin
  [ "$status" -eq 0 ]
  [ "$output" = "$BATS_TEST_TMPDIR/target/tmp" ]
}

@test "rustup resolves the selected compiler before sanitizing the worker environment" {
  touch "$SCCACHE_CONF"
  export RUSTUP_HOME="$BATS_TEST_TMPDIR/custom home" RUSTUP_TOOLCHAIN=nightly
  mkdir -p "$RUSTUP_HOME/nightly"
  cat >"$BATS_TEST_TMPDIR/rustup" <<'SCRIPT'
#!/usr/bin/env bash
[[ $* == 'which rustc' ]] || exit 1
echo "$RUSTUP_HOME/$RUSTUP_TOOLCHAIN/rustc"
SCRIPT
  ln -s rustup "$BATS_TEST_TMPDIR/rustc"
  printf '%s\n' '#!/usr/bin/env bash' 'echo "nightly $*"' >"$RUSTUP_HOME/nightly/rustc"
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
[[ -z ${SECRET_CANARY:-} && -z ${RUSTUP_HOME:-} ]] || exit 1
exec "$@"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/rustup" "$RUSTUP_HOME/nightly/rustc"
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc --crate-type lib
  [ "$status" -eq 0 ]
  [ "$output" = 'nightly --crate-type lib' ]
}

@test "explicit offload preserves Cargo's rustup selection" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$RUSTUP_HOME $RUSTUP_TOOLCHAIN"' >"$BATS_TEST_TMPDIR/cargo"
  run env RUSTUP_HOME=/example RUSTUP_TOOLCHAIN=nightly bash -euo pipefail "$script" offload build
  [ "$status" -eq 0 ]
  [ "$output" = '/example nightly' ]
}

@test "a renamed Rust compiler retains its generated setting" {
  touch "$SCCACHE_CONF"
  export OUT_DIR="$BATS_TEST_TMPDIR/build/out" GENERATED_SUFFIX=custom
  mkdir -p "$OUT_DIR"
  echo 'cargo::rustc-env=GENERATED_SUFFIX=custom' >"$OUT_DIR/../output"
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$GENERATED_SUFFIX $*"' >"$BATS_TEST_TMPDIR/rustc-nightly"
  chmod +x "$BATS_TEST_TMPDIR/rustc-nightly"
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc-nightly --crate-type lib
  [ "$status" -eq 0 ]
  [ "$output" = 'custom --crate-type lib' ]
}

@test "custom SDK header paths stay with the local compiler" {
  native_fixture
  mkdir "$BATS_TEST_TMPDIR/sdk"
  echo sdk-only >"$BATS_TEST_TMPDIR/sdk/probe.h"
  cat >"$BATS_TEST_TMPDIR/cc" <<'SCRIPT'
#!/usr/bin/env bash
cat "${CPATH:-${C_INCLUDE_PATH:-${CPLUS_INCLUDE_PATH:-}}}/probe.h"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/cc"
  ln -s cc "$BATS_TEST_TMPDIR/c++"
  for key in CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH; do
    compiler=cc
    if [[ $key == CPLUS_INCLUDE_PATH ]]; then compiler=c++; fi
    run env "$key=$BATS_TEST_TMPDIR/sdk" bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$compiler" -c example.c
    [ "$status" -eq 0 ]
    [ "$output" = sdk-only ]
  done
}

@test "explicit offload keeps custom include paths for local build scripts" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$CPATH $C_INCLUDE_PATH $CPLUS_INCLUDE_PATH"' >"$BATS_TEST_TMPDIR/cargo"
  run env CPATH=/all C_INCLUDE_PATH=/c CPLUS_INCLUDE_PATH=/cpp bash -euo pipefail "$script" offload build
  [ "$status" -eq 0 ]
  [ "$output" = '/all /c /cpp' ]
}

@test "pinned native timestamps bypass the cache that strips the epoch" {
  native_fixture
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$SOURCE_DATE_EPOCH $*"' >"$BATS_TEST_TMPDIR/cc"
  chmod +x "$BATS_TEST_TMPDIR/cc"
  run env SOURCE_DATE_EPOCH=1234567890 bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" cc -c clock.c
  [ "$status" -eq 0 ]
  [ "$output" = "1234567890 -c clock.c" ]
}

target_fixture() {
  cat >"$BATS_TEST_TMPDIR/rustc" <<'SCRIPT'
#!/usr/bin/env bash
[[ $* == '--print target-list' && -z ${CC_local_note:-} ]] || exit 1
echo x86_64-unknown-linux-gnu
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/rustc"
}

@test "explicit offload retains fixed timestamps and target-specific native drivers" {
  target_fixture
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  cat >"$BATS_TEST_TMPDIR/cargo" <<'SCRIPT'
#!/usr/bin/env bash
set -eu
[[ -z ${CC_SECRET:-} && -z ${SECRET_CANARY:-} ]]
[[ $(printenv CC_x86_64-unknown-linux-gnu) == cross-cc ]]
[[ $CXX_x86_64_unknown_linux_gnu == cross-cxx ]]
[[ $HOST_CC == build-cc && $TARGET_CXX == target-cxx ]]
"$CC" "$CXX"
SCRIPT
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$1 $CPATH $SOURCE_DATE_EPOCH"' >"$BATS_TEST_TMPDIR/selected-cc"
  chmod +x "$BATS_TEST_TMPDIR/selected-cc"
  run env CC_SECRET=private CC=selected-cc CXX=selected-cxx CPATH=/sdk SOURCE_DATE_EPOCH=1234567890 \
    CC_x86_64-unknown-linux-gnu=cross-cc CXX_x86_64_unknown_linux_gnu=cross-cxx \
    HOST_CC=build-cc TARGET_CXX=target-cxx bash -euo pipefail "$script" offload build
  [ "$status" -eq 0 ]
  [ "$output" = "selected-cxx /sdk 1234567890" ]
}

@test "explicit offload excludes lowercase notes from native target overrides" {
  target_fixture
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' '[[ ! -v CC_local_note && ! -v ARFLAGS_private_note ]] && echo "$CC_x86_64_unknown_linux_gnu"' >"$BATS_TEST_TMPDIR/cargo"
  run env CC_local_note=canary ARFLAGS_private_note=canary CC_x86_64_unknown_linux_gnu=kept bash -euo pipefail "$script" offload build
  [ "$status" -eq 0 ]
  [ "$output" = kept ]
}

@test "explicit offload stops before Cargo when target discovery fails" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'touch "$XDG_RUNTIME_DIR/started"' >"$BATS_TEST_TMPDIR/cargo"
  run env RUSTC=false CC_x86_64_unknown_linux_gnu=selected bash -euo pipefail "$script" offload build
  [ "$status" -ne 0 ]
  [[ $output == *"target-list"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/started" ]
}

@test "Rust links retain the local library search path" {
  touch "$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'echo "$LIBRARY_PATH $*"' >"$BATS_TEST_TMPDIR/rustc"
  chmod +x "$BATS_TEST_TMPDIR/rustc"
  run env LIBRARY_PATH=/fixture bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc main.rs -lfixture
  [ "$status" -eq 0 ]
  [ "$output" = "/fixture main.rs -lfixture" ]
}

@test "explicit offload preserves named Nix inputs for local native drivers" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'exec "$CC"' >"$BATS_TEST_TMPDIR/cargo"
  cat >"$BATS_TEST_TMPDIR/native" <<'SCRIPT'
#!/usr/bin/env bash
[[ ! -v SECRET_CANARY && ! -v NIX_PRIVATE_NOTE ]] || exit 1
[[ $NIX_CC_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu == 1 && $NIX_BINTOOLS_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu == 1 ]] || exit 1
echo "$NIX_CC $NIX_BINTOOLS $NIX_CFLAGS_COMPILE $NIX_LDFLAGS"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/native"
  run env CC=native NIX_PRIVATE_NOTE=canary NIX_CC=/cc NIX_BINTOOLS=/tools \
    NIX_CC_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu=1 NIX_BINTOOLS_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu=1 \
    NIX_CFLAGS_COMPILE="-isystem /headers" NIX_LDFLAGS="-L/libs -lfixture" bash -euo pipefail "$script" offload build
  [ "$status" -eq 0 ]
  [ "$output" = "/cc /tools -isystem /headers -L/libs -lfixture" ]
}

@test "inherited tar exclusions cannot remove compiler files" {
  native_fixture
  printf '%s\n' '#!/usr/bin/env bash' 'exit 0' >"$BATS_TEST_TMPDIR/sccache"
  run env TAR_OPTIONS=--exclude=wrapper bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$root/bin/cc" -c example.c
  [ "$status" -eq 0 ]
  [ "$(tar -xOzf "$XDG_RUNTIME_DIR"/kepler-cc-*/toolchain.tar.gz)" = "test compiler" ]
}

@test "missing build output retains Cargo override settings locally" {
  touch "$SCCACHE_CONF"
  printf '%s\n' '#!/usr/bin/env bash' 'printenv OVERRIDE_SETTING' >"$BATS_TEST_TMPDIR/rustc"
  chmod +x "$BATS_TEST_TMPDIR/rustc"
  run env OUT_DIR="$BATS_TEST_TMPDIR/out" OVERRIDE_SETTING=local bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" rustc --crate-type lib
  [ "$status" -eq 0 ]
  [ "$output" = local ]
}

@test "a cc alias for g++ runs the selected driver without packaging" {
  native_fixture
  ln -s "$root/bin/g++" "$BATS_TEST_TMPDIR/cc"
  echo 'template<class T> struct RequiresCpp {};' >"$BATS_TEST_TMPDIR/example.c"
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$BATS_TEST_TMPDIR/cc" -fsyntax-only "$BATS_TEST_TMPDIR/example.c"
  [ "$status" -eq 0 ]
  [ ! -e "$BATS_TEST_TMPDIR/queries" ]
}

@test "Nix hardening matches direct GCC and stays local through both launchers" {
  native_fixture
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  export OFFLOAD_WRAPPER="$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh"
  cat >"$BATS_TEST_TMPDIR/cargo" <<'SCRIPT'
#!/usr/bin/env bash
exec bash -euo pipefail "$RUSTC_WRAPPER" "$@"
SCRIPT
  export NIX_CC_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu=1
  args=("$root/bin/cc" -E -dM -x c /dev/null)
  for policy in NIX_HARDENING_ENABLE=stackprotector NIX_HARDENING_DISABLE=stackprotector; do
    run env "$policy" "${args[@]}"
    [ "$status" -eq 0 ]
    expected=$output
    if [[ $policy == NIX_HARDENING_ENABLE=* ]]; then [[ $expected == *"__SSP_STRONG__"* ]]; fi
    for launcher in "$OFFLOAD_WRAPPER" "$script"; do
      run env "$policy" bash -euo pipefail "$launcher" "${args[@]}"
      [ "$status" -eq 0 ]
      [ "$output" = "$expected" ]
      [ ! -e "$BATS_TEST_TMPDIR/queries" ]
    done
  done
}

@test "both launchers preserve explicit Rust feature policy locally" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  export OFFLOAD_WRAPPER="$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh"
  printf '%s\n' '#!/usr/bin/env bash' 'exec bash -euo pipefail "$RUSTC_WRAPPER" "$@"' >"$BATS_TEST_TMPDIR/cargo"
  printf '%s\n' '#!/usr/bin/env bash' 'printenv RUSTC_BOOTSTRAP' >"$BATS_TEST_TMPDIR/rustc"
  chmod +x "$BATS_TEST_TMPDIR/rustc"
  for policy in -1 1 my_crate; do
    for launcher in "$OFFLOAD_WRAPPER" "$script"; do
      run env RUSTC_BOOTSTRAP="$policy" bash -euo pipefail "$launcher" rustc --crate-type lib
      [ "$status" -eq 0 ]
      [ "$output" = "$policy" ]
    done
  done
}

@test "both launchers link a library available only through Nix linker flags" {
  native_fixture
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  export OFFLOAD_WRAPPER="$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh"
  printf '%s\n' '#!/usr/bin/env bash' 'exec bash -euo pipefail "$RUSTC_WRAPPER" "$@"' >"$BATS_TEST_TMPDIR/cargo"
  cd "$BATS_TEST_TMPDIR"
  echo 'int fixture(void){ return 42; }' | "$root/bin/cc" -x c -c - -o fixture.o
  ar rcs libkepler_fixture.a fixture.o
  echo 'int fixture(void); int main(void){return fixture()!=42;}' >main.c
  for key in NIX_CFLAGS_LINK NIX_LDFLAGS_BEFORE; do
    for launcher in "$OFFLOAD_WRAPPER" "$script"; do
      run env "$key=-L$PWD" bash -euo pipefail "$launcher" "$root/bin/cc" main.c -lkepler_fixture -o probe
      [ "$status" -eq 0 ]
      ./probe
      [ ! -e "$BATS_TEST_TMPDIR/queries" ]
    done
  done
}

@test "explicit offload keeps the cc-rs parsing mode with quoted flags" {
  echo '{"SchedulerStatus":["url",{"num_servers":1}]}' >"$SCCACHE_CONF"
  target_fixture
  cat >"$BATS_TEST_TMPDIR/cargo" <<'SCRIPT'
#!/usr/bin/env bash
[[ $CC_SHELL_ESCAPED_FLAGS == 1 && ! -v CC_local_note && ! -v CC_SECRET ]] || exit 1
echo "$CFLAGS $CPPFLAGS $RANLIB $CXXSTDLIB_STATIC $CRATE_CC_NO_DEFAULTS"
SCRIPT
  flags="-I'/sdk headers'"
  run env CC_SHELL_ESCAPED_FLAGS=1 CC_local_note=private CC_SECRET=private CFLAGS="$flags" CPPFLAGS=-DFOO RANLIB=ranlib CXXSTDLIB_STATIC=1 CRATE_CC_NO_DEFAULTS=1 bash -euo pipefail "$script" offload build
  [ "$status" -eq 0 ]
  [ "$output" = "$flags -DFOO ranlib 1 1" ]
}
