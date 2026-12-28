# Kepler storage verification

**Status:** Implementation plan based on c994fff5 and homelab-gitops bc4110b.

The [request](behavior.md) covers recovery, startup ordering, snapshot monitoring,
SSD telemetry and etcd alerts. It excludes hardware replacement and deployment.
The original plan coupled token setup to snapshot provisioning. Independent
review identified the shared dependency and the risk of trusting a visible
path after a late mount. Keep the token independent. Check every control-plane
share before start and observe its actual root afterwards.

The host owns modules/hosts/kepler/k3s-cluster.nix and the adjacent
kepler-storage.feature. The startup scenario binds to
`nix eval --offline --impure --json --file tests/kepler-fast-state/storage.nix`
and the filesystem and SMART cases to `pytest -q tests/kepler-fast-state`.
Check the mount dependency for all three servers, failed preparation on the
wrong disk and valid measurements despite historical SMART warnings.
The GitOps consumer owns platform/monitoring/files/alerting/storage-rules.yaml
and its adjacent feature. Its monitoring contract evaluates the exact expressions
with promtool. Expect a missing-collector alert until the separately authorized host rollout delivers metrics.
