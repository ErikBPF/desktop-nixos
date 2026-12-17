# Kepler fetch recovery and Gitleaks comparison

> continue

## Outcome and why

On December 17 the scheduled homelab-iac public fetch failed. Fallback
inspection completed at the same revision observed upstream later that
morning. Kepler correctly reported failed collection. A later run fetched
successfully, all ten reports were healthy again and Grafana cleared the
incident. The original Git error was discarded. There is no evidence to
attribute this failure to any specific network or server condition.

## Changes

The [repository observer](../../reference/repository-scan.md#kepler-recurring-reports)
retries nonzero Git fetch exits under the existing deadline and records the
last failure category. It preserves the unprivileged, anonymous public fetch
and the offline private scan. No private fetch, secret access, scanner
exclusion, review exemption or notification destination changed.

A private aggregate identifies changes among unreviewed matches, including
replacements at the same positive count. Prometheus receives only the time
of the change. Each repository and cadence has an independent baseline.
An edit elsewhere in a matched file can prompt review. A substitution that
also reduces the count can escape detection.

## Verification and revision

The initial retry fixture failed against the missing interface. The first
replacement fixture failed because there was no change timestamp. Review
identified another failing sequence in which a failed scan erased the last
comparable baseline. The revised observer keeps the baseline through gaps.
The GitOps rule allows two hours for publication, accounting for the
110-minute batch timeout and five-minute alert hold.

All 29 repository tests passed, including ordering, retry exhaustion,
deadline and redaction controls. The Grafana fixtures cover replacement,
expired and future timestamps and delayed publication. These checks do
not establish receipt of any Discord message.

## Rollout and recovery

Upgrade the standalone Kepler package first. Check the first comparable
daily and history reports before relying on replacement coverage. Keep
the previous package rooted. Reverting the GitOps expression restores
count-only monitoring. Restoring the earlier package then stops emitting
the change timestamp. Neither rollback requires removing a rule UID or
changing the collectors on Discovery.

## Review of 6e7be325

Both new regression cases failed before repair. A transient read error
could replace the previous receipt. Only a missing file now permits
initialization after an I/O error. Other I/O failures skip publication of
that receipt and fail the service. A failed ClamAV run retains valid
Gitleaks counts while preserving the comparison baseline. The next
successful run records the replacement at recovery time.
