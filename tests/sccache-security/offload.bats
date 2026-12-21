#!/usr/bin/env bats

setup() {
  export XDG_RUNTIME_DIR="$BATS_TEST_TMPDIR" SCCACHE_CONF="$BATS_TEST_TMPDIR/config"
  export PATH="$BATS_TEST_TMPDIR:$PATH" SCCACHE_WEBDAV_ENDPOINT=http://localhost:4321/
  export SECRET_CANARY=private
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
  [ "$output" = "sccache 0 4 $XDG_RUNTIME_DIR/sccache-offload.sock test --workspace" ]
}
