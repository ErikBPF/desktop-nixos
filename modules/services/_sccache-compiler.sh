# Cargo and cc-rs both call RUSTC_WRAPPER with the compiler as argument one.
# Keep non-login sessions and missing enrollment usable without uploading data.
if [[ -z ${XDG_RUNTIME_DIR:-} || -z ${SCCACHE_WEBDAV_ENDPOINT:-} || ! -r $SCCACHE_CONF ]]; then
  exec "$@"
fi

# Cargo writes arbitrary build-script settings next to OUT_DIR. Preserve them
# locally instead of silently dropping them or forwarding them to the pool.
if [[ ${1##*/} == rustc ]]; then
  for arg in "$@"; do
    if [[ $arg == --test ]]; then exec "$@"; fi
  done
  if [[ -n ${OUT_DIR:-} && -f $OUT_DIR/../output ]] &&
      grep -Eq '^cargo::?rustc-env=' "$OUT_DIR/../output"; then
    exec "$@"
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
    LD_LIBRARY_PATH NIX_CC NIX_BINTOOLS NIX_CFLAGS_COMPILE NIX_LDFLAGS; do
  if [[ -v $key ]]; then clean+=("$key=${!key}"); fi
done

# Idle daemons leave their socket file behind. A filesystem check alone would
# let the next invocation auto-start a daemon without the compiler archive.
gcc_running() {
  [[ -S $socket ]] && grep -Fq " $socket" /proc/net/unix
}

# ldd cannot discover a shell wrapper's runtime. Package the exact immutable
# store closure once, keeping different development shells on separate sockets.
prepare_gcc() (
  set -euo pipefail
  umask 077
  local dir=$XDG_RUNTIME_DIR/kepler-cc-$hash
  mkdir -p "$dir"
  exec 9>"$dir/lock"
  flock 9
  if gcc_running; then exit 0; fi
  trap 'rm -f "$dir/client.toml" "$dir/archive.tmp"' EXIT
  if [[ ! -s $dir/toolchain.tar.gz ]]; then
    nix-store --query --requisites "$root" | cut -c2- | LC_ALL=C sort | \
      tar --sort=name --hard-dereference -C / --files-from=- -cf - | \
      gzip -1n >"$dir/archive.tmp"
    mv "$dir/archive.tmp" "$dir/toolchain.tar.gz"
  fi
  # Only the daemon bootstrap needs the combined config. Remove it on exit.
  cat "$SCCACHE_CONF" >"$dir/client.toml"
  for name in gcc g++ cc c++; do
    cat >>"$dir/client.toml" <<TOML

[[dist.toolchains]]
type = "path_override"
compiler_executable = "$root/bin/$name"
archive = "$dir/toolchain.tar.gz"
archive_compiler_executable = "$root/bin/$name"
TOML
  done
  "${clean[@]}" SCCACHE_SERVER_UDS="$socket" SCCACHE_CONF="$dir/client.toml" \
    sccache --dist-status >/dev/null 9>&-
)

compiler=$1
if [[ $compiler != */* ]]; then compiler=$(command -v -- "$compiler"); fi
if [[ $compiler =~ ^(/nix/store/([a-z0-9]{32})-gcc-wrapper-[a-zA-Z0-9._+-]+)/bin/(cc|gcc|c\+\+|g\+\+)$ ]]; then
  root=${BASH_REMATCH[1]}
  hash=${BASH_REMATCH[2]}
  socket=$XDG_RUNTIME_DIR/sccache-cc-$hash.sock
  if ! gcc_running; then prepare_gcc; fi
fi
exec "${clean[@]}" SCCACHE_SERVER_UDS="$socket" sccache "$@"
