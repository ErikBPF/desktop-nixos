if [[ ${1:-} == offload ]]; then shift; fi
if [[ ! -r $SCCACHE_CONF ]]; then
  echo "Cannot read distributed sccache credentials" >&2
  exit 1
fi

# sccache sends the compiler environment to the worker. Start a separate daemon.
clean=(env -i HOME="$HOME" PATH="$PATH" SCCACHE_CONF="$SCCACHE_CONF"
  SCCACHE_SERVER_UDS="${XDG_RUNTIME_DIR:?}/sccache-offload.sock"
  SCCACHE_WEBDAV_ENDPOINT="$SCCACHE_WEBDAV_ENDPOINT" SCCACHE_WEBDAV_DISABLE_CREATE_DIR=true)
if ! "${clean[@]}" sccache --dist-status | jq -e '.SchedulerStatus[1].num_servers > 0' >/dev/null; then
  echo "No sccache workers available. Use RUSTC_WRAPPER= cargo for local builds." >&2
  exit 1
fi
for key in RUSTC RUSTC_WORKSPACE_WRAPPER RUSTUP_HOME RUSTUP_TOOLCHAIN \
    CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH GCC_EXEC_PREFIX COMPILER_PATH LIBRARY_PATH; do
  if [[ -v $key ]]; then clean+=("$key=${!key}"); fi
done
exec "${clean[@]}" RUSTC_WRAPPER="$OFFLOAD_WRAPPER" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=4 cargo "$@"
