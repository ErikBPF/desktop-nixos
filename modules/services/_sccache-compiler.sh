# Cargo and cc-rs both call RUSTC_WRAPPER with the compiler as argument one.
# Keep non-login sessions and missing enrollment usable without uploading data.
if [[ -z ${XDG_RUNTIME_DIR:-} || -z ${SCCACHE_WEBDAV_ENDPOINT:-} || ! -r $SCCACHE_CONF ]]; then
  exec "$@"
fi

# Cargo nests a workspace wrapper before rustc. Preserve its environment.
if [[ ${2:-} == rustc || ${2:-} == */rustc ]]; then exec "$@"; fi

# Only filter compiler invocations whose input contract we know. Other
# drivers and SDK-specific native builds need the caller's full environment.
# Rust can invoke the same native linker as C and C++.
for key in GCC_EXEC_PREFIX COMPILER_PATH LIBRARY_PATH \
    NIX_CFLAGS_COMPILE_BEFORE NIX_CFLAGS_LINK NIX_CXXSTDLIB_COMPILE NIX_CXXSTDLIB_LINK \
    NIX_LDFLAGS_BEFORE NIX_LDFLAGS_AFTER NIX_LDFLAGS_HARDEN NIX_DYNAMIC_LINKER \
    NIX_IGNORE_LD_THROUGH_GCC NIX_SET_BUILD_ID NIX_DONT_SET_RPATH; do
  if [[ -v $key ]]; then exec "$@"; fi
done
case ${1##*/} in
  rustc)
    if [[ -v RUSTC_BOOTSTRAP ]]; then exec "$@"; fi
    ;;
  cc|gcc|c++|g++)
    # sccache strips SOURCE_DATE_EPOCH before invoking the compiler.
    for key in NIX_HARDENING_ENABLE NIX_HARDENING_DISABLE SOURCE_DATE_EPOCH CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH; do
      if [[ -v $key ]]; then exec "$@"; fi
    done
    ;;
  *) exec "$@" ;;
esac

# Cargo writes arbitrary build-script settings next to OUT_DIR. Preserve them
# locally instead of silently dropping them or forwarding them to the pool.
if [[ ${1##*/} == rustc ]]; then
  # Harness-free tests lack --test. Cargo binary names can contain hyphens,
  # so shell variable-name expansion alone would miss some paths.
  if [[ -v CARGO_TARGET_TMPDIR ]]; then exec "$@"; fi
  if env -0 | grep -z '^CARGO_BIN_EXE_' >/dev/null; then exec "$@"; fi
  for arg in "$@"; do
    if [[ $arg == --test ]]; then exec "$@"; fi
  done
  if [[ -n ${OUT_DIR:-} ]]; then
    # Cargo links overrides can supply rustc-env without a build report.
    report=$OUT_DIR/../output
    [[ -f $report && -r $report ]] || exec "$@"
    if grep -Eq '^cargo::?rustc-env=' "$report"; then
      exec "$@"
    elif [[ $? != 1 ]]; then
      exec "$@"
    fi
  fi
fi

socket=$XDG_RUNTIME_DIR/sccache-offload.sock
# sccache forwards its environment to workers. Keep Cargo metadata needed by
# env! and the Nix compiler, never the entire project or login environment.
clean=(env -i HOME="$HOME" PATH="$PATH" SCCACHE_CONF="$SCCACHE_CONF"
  SCCACHE_WEBDAV_ENDPOINT="$SCCACHE_WEBDAV_ENDPOINT" SCCACHE_WEBDAV_DISABLE_CREATE_DIR=true)
for key in CARGO CARGO_MANIFEST_DIR CARGO_MANIFEST_PATH CARGO_CRATE_NAME CARGO_BIN_NAME \
    CARGO_PKG_NAME CARGO_PKG_VERSION CARGO_PKG_VERSION_MAJOR CARGO_PKG_VERSION_MINOR \
    CARGO_PKG_VERSION_PATCH CARGO_PKG_VERSION_PRE CARGO_PKG_AUTHORS CARGO_PKG_DESCRIPTION \
    CARGO_PKG_HOMEPAGE CARGO_PKG_REPOSITORY CARGO_PKG_LICENSE CARGO_PKG_LICENSE_FILE \
    CARGO_PKG_RUST_VERSION CARGO_PKG_README CARGO_PRIMARY_PACKAGE OUT_DIR \
    NIX_CC_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu NIX_BINTOOLS_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu \
    NIX_HARDENING_ENABLE NIX_HARDENING_DISABLE \
    LD_LIBRARY_PATH NIX_CC NIX_BINTOOLS NIX_ENFORCE_NO_NATIVE NIX_CFLAGS_COMPILE NIX_LDFLAGS; do
  if [[ -v $key ]]; then clean+=("$key=${!key}"); fi
done

# ldd cannot inspect a shell wrapper. Serialize only archive creation.
prepare_gcc() (
  unset TAR_OPTIONS GZIP
  set -euo pipefail
  exec 9>"$dir/lock" || exit 1
  flock 9 || exit 1
  if [[ -s $dir/toolchain.tar.gz ]]; then exit 0; fi
  trap 'rm -f "$dir/archive.tmp"' EXIT
  nix-store --query --requisites "$root" | cut -c2- | LC_ALL=C sort | \
    tar --sort=name --hard-dereference -C / --files-from=- -cf - | \
    gzip -1n >"$dir/archive.tmp" || exit 1
  mv "$dir/archive.tmp" "$dir/toolchain.tar.gz"
)

compiler=$1
if [[ $compiler != */* ]]; then compiler=$(command -v -- "$compiler"); fi
# Resolve rustup links (including hard links) in the caller's environment.
# Do not substitute a different rustc for an explicit non-rustup compiler.
if [[ ${compiler##*/} == rustc ]]; then
  rustup=${compiler%/*}/rustup
  if [[ ! $compiler -ef $rustup ]]; then rustup=$(command -v rustup || true); fi
  if [[ -n $rustup && $compiler -ef $rustup ]]; then
    selected=$("$rustup" which rustc) || exec "$@"
    if [[ ! -x $selected || $selected -ef $compiler ]]; then exec "$@"; fi
    shift
    set -- "$selected" "$@"
  fi
fi

case ${compiler##*/} in
  cc|gcc|c++|g++) resolved=$(realpath -m -- "$compiler") ;;
  *) resolved= ;;
esac
if [[ $resolved =~ ^(/nix/store/([a-z0-9]{32})-gcc-wrapper-[a-zA-Z0-9._+-]+)/bin/(cc|gcc|c\+\+|g\+\+)$ ]]; then
  root=${BASH_REMATCH[1]}
  hash=${BASH_REMATCH[2]}
  driver=$root/bin/${compiler##*/}
  [[ -x $driver && $driver -ef $compiler ]] || exec "$@"
  socket=$XDG_RUNTIME_DIR/sccache-cc-$hash.sock
  dir=$XDG_RUNTIME_DIR/kepler-cc-$hash
  (umask 077; mkdir -p "$dir") || exec "$@"
  if [[ ! -s $dir/toolchain.tar.gz ]] && ! prepare_gcc; then
    echo "Cannot package Nix GCC, compiling locally" >&2
    exec "$@"
  fi

  # Any compile can auto-start a new daemon. Keep its private configuration
  # until that client exits, without holding the archive lock during compilation.
  conf=$(mktemp "$dir/client.XXXXXXXX.toml") || exec "$@"
  trap 'rm -f "$conf"' EXIT
  cat "$SCCACHE_CONF" >"$conf" || { "$@"; exit; }
  for name in gcc g++ cc c++; do
    cat >>"$conf" <<TOML || { "$@"; exit; }

[[dist.toolchains]]
type = "path_override"
compiler_executable = "$root/bin/$name"
archive = "$dir/toolchain.tar.gz"
archive_compiler_executable = "$root/bin/$name"
TOML
  done
  shift
  "${clean[@]}" SCCACHE_SERVER_UDS="$socket" SCCACHE_CONF="$conf" \
    sccache "$driver" "$@"
else
  if [[ ${compiler##*/} != rustc ]]; then exec "$@"; fi
  exec "${clean[@]}" SCCACHE_SERVER_UDS="$socket" sccache "$@"
fi
