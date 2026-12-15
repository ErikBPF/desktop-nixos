# Offline observation

The [repository scanner](../../reference/repository-scan.md) tests use a disposable Git repository. Run `pytest -q tests/repository-scan`. Missing coverage and scanner failure cannot serve as a complete clean scan.

For host evidence run `python3 -B tests/audit-observation.py`. Use sanitized, nonoverlapping segments from the same observation window in rotation order. Each entry represents one response classified as denied, confirmed policy change or other. Count only successful policy changes. Do not submit logs, identifiers, request bodies or credentials. The input is already classified. No reader or exporter is installed.

```sh
python3 -B scripts/audit-observation.py <<'JSON'
{"segments":[["denied","other"],["policy_change","denied"]],"delivery_gap":true,"lost":3,"watch_keys":["auth_config","shadow_changes","passwd_changes","group_changes","sudoers_changes"]}
JSON
```

Expect two denials, one change, a reported gap, three cumulative lost kernel events and missing sudo_log. Counts cover only observed segments. Supply delivery_gap from independent collector evidence. A quiet period cannot establish a gap. Use lost from the same host's audit status. This is a cumulative counter, not a rate. Watch key presence checks names only against modules/security/audit.nix. Omit watch_keys for exempt hosts or unavailable evidence. Null output means unknown.
