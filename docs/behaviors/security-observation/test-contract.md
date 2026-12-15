# Offline observation

For host-local processing, see [Discovery OpenBao audit counters](openbao-audit-contract.md).

The [repository scanner](../../reference/repository-scan.md) tests use a disposable Git repository. Run `pytest -q tests/repository-scan`. Missing coverage and scanner failure cannot serve as a complete clean scan.

For host evidence run `python3 -B tests/audit-observation.py`. Use sanitized, nonoverlapping segments from the same observation window in rotation order. Each entry represents one response classified as denied, confirmed policy change or other. Count only successful policy changes. Do not submit logs, identifiers, request bodies or credentials. The input is already classified. No reader or exporter is installed.

```sh
python3 -B scripts/audit-observation.py <<'JSON'
{"segments":[["denied","other"],["policy_change","denied"]],"delivery_gap":true,"lost":3,"watch_keys":["auth_config","shadow_changes","passwd_changes","group_changes","sudoers_changes"]}
JSON
```

Expect two denials, one change, a reported gap, three cumulative lost kernel events and missing sudo_log. Counts cover only observed segments. Supply delivery_gap from independent collector evidence. A quiet period cannot establish a gap. Use lost from the same host's audit status. This is a cumulative counter, not a rate. Watch key presence checks names only against modules/security/audit.nix. Omit watch_keys for exempt hosts or unavailable evidence. Null output means unknown.

## Kepler Compose recovery

Run `python3 -B tests/sync-observation.py` from the repository with the pinned flake inputs cached. This evaluates Kepler's Podman init default offline and tests synthetic restart and mount evidence.

On Kepler, run `python3 -B scripts/sync-observation.py` as the rootless Compose owner. It reads the user unit and local Podman metadata, including OCI specs which may contain credentials. Keep those files local. Only counts, status and executable availability go to stdout. No timer or notification is installed.

Investigate `failed`, `restart-loop` (currently waiting for another retry after at least two restarts), a missing executable or any `pinned` init mount. A store path can disappear during garbage collection even if it works today. Check `retrying` again after 30 seconds. A historical restart count alone does not indicate failure. Missing evidence gives `unknown` or a null inventory. Expect two stable mounts for the current Restic pair. The last OCI spec cannot prove the next start will succeed.

Check the existing Grafana rule `restic-kepler-backups-stale` separately for missing or older than 30-hour PostgreSQL, configs and offsite success timestamps. A successful Compose start cannot establish backup freshness or recoverability.
