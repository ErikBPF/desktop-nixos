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
  echo "No sccache workers available. Use ordinary cargo for local builds." >&2
  exit 1
fi
exec "${clean[@]}" RUSTC_WRAPPER=sccache CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=4 cargo "$@"
