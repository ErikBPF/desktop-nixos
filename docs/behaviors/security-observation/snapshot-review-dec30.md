# Daily snapshot review, 30 December 2026

> do fixes on subagents. Also create a subagent to improve argus flow

Kepler reported one unreviewed match each for desktop-nixos at
`2967e5ba` and homelab-iac at `7e2085a`. The [previous review](snapshot-review.md)
covers the same Discord allowlist and provider signing fingerprint.
The full matching lines are byte-identical to those at `3e71173c` and
`a8131bc53` respectively. The Discord line moved from 106 to 120 in
`modules/hosts/discovery/hermes-oci.nix`. The provider fingerprint remains
on line 7 of `components/litellm/provider-source-lock.json`.

The exact repository, blob, rule and coordinates in
`scripts/repository-scan.py` now credit those two observations.
`test_snapshot_review_is_scoped_to_exact_repo_blob_and_span` failed
on the new Discord case before the update. Afterward, all 33 tests in
`pytest -q tests/repository-scan` passed, including changed digest and
span controls. Both pinned scans with `--gitleaks` went from two reviewed
matches to three of three. Coverage remains partial under the existing
exclusions. Lint and formatting checks passed.

Kepler still runs the previous package. After approved rollout follow
the [scanner guide](../../reference/repository-scan.md) to run the daily
job and inspect the nested results. Revert both entries and rebuild to
restore unreviewed status. No credentials or alert rules changed.

## Review and revision

Independent review of draft tree `f88f27f0` confirmed both exact matches
and the negative controls. No broader exception is needed. The Python
test exercises the classifier directly. No deployment is part of this change.

## Deployment check at 5987547f

The first daily scan after rollout credited all three homelab-iac matches
and two of three desktop-nixos matches. PR #712 changed line 50 of
`hermes-oci.nix` while the scanner change was under review. Line 120
is byte-identical to the reviewed line at `2967e5ba`. Recomputing the
unreviewed set from the new blob digest and the same Discord rule and
coordinates reproduced the daily report digest exactly.

The snapshot assertion failed before adding the new exact tuple. Retain
both reviewed versions so older pinned snapshots still classify correctly.
No new path exclusion or change to historical review is needed.

PR #713 landed during verification and moved the identical line to 126.
At `2a053e7b`, both the new test and pinned scan reproduced the missing
credit. The one unreviewed digest matched the updated blob, rule and
coordinates. The two exact additions retain both observed snapshots.
