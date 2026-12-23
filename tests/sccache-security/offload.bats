#!/usr/bin/env bats

setup() {
  export XDG_RUNTIME_DIR="$BATS_TEST_TMPDIR" SCCACHE_CONF="$BATS_TEST_TMPDIR/config"
  export PATH="$BATS_TEST_TMPDIR:$PATH" SCCACHE_WEBDAV_ENDPOINT=http://localhost:4321/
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
  export CARGO_PKG_NAME=example CARGO_REGISTRIES_PRIVATE_TOKEN=canary CARGO_PKG_TOKEN=canary
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
[[ -z ${SECRET_CANARY:-} && -z ${CARGO_REGISTRIES_PRIVATE_TOKEN:-} && -z ${CARGO_PKG_TOKEN:-} ]] || exit 1
echo "$SCCACHE_SERVER_UDS $CARGO_PKG_NAME $*"
SCRIPT
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" echo --crate-name example
  [ "$status" -eq 0 ]
  [ "$output" = "$XDG_RUNTIME_DIR/sccache-offload.sock example echo --crate-name example" ]
}

@test "without enrollment the default wrapper runs the compiler locally" {
  run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" echo local
  [ "$status" -eq 0 ]
  [ "$output" = local ]
}

@test "cc and c++ share a closure archive and temporary credentials stay outside it" {
  root=/nix/store/0123456789abcdfghijklmnpqrsvwxyz-gcc-wrapper-15.3.0
  echo "fake-client-config" >"$SCCACHE_CONF"
  echo "test compiler" >"$BATS_TEST_TMPDIR/wrapper"
  cat >"$BATS_TEST_TMPDIR/nix-store" <<'SCRIPT'
#!/usr/bin/env bash
echo "$3" >>"$XDG_RUNTIME_DIR/queries"
echo "$XDG_RUNTIME_DIR/wrapper"
SCRIPT
  chmod +x "$BATS_TEST_TMPDIR/nix-store"
  cat >"$BATS_TEST_TMPDIR/sccache" <<'SCRIPT'
#!/usr/bin/env bash
set -eu
if [[ $1 == --dist-status ]]; then
  grep -q 'type = "path_override"' "$SCCACHE_CONF"
  grep -Fq '/bin/c++"' "$SCCACHE_CONF"
  grep -Fq '/bin/cc"' "$SCCACHE_CONF"
  [[ $(stat -c %a "$SCCACHE_CONF") == 600 ]]
else
  [[ $SCCACHE_SERVER_UDS == */sccache-cc-*.sock ]]
fi
SCRIPT
  for name in cc c++; do
    run bash -euo pipefail "$BATS_TEST_DIRNAME/../../modules/services/_sccache-compiler.sh" "$root/bin/$name" -c example.c
    [ "$status" -eq 0 ]
  done
  [ "$(cat "$BATS_TEST_TMPDIR/queries")" = "$root" ]
  [ "$(tar -xOzf "$XDG_RUNTIME_DIR"/kepler-cc-*/toolchain.tar.gz)" = "test compiler" ]
  [ -z "$(find "$XDG_RUNTIME_DIR" -name client.toml)" ]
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
