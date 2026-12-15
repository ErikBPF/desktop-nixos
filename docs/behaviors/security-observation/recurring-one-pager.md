# Recurring repository observation on Kepler

**15 December 2026 UTC · desktop-nixos · based on PR #637**

> close remaing gaps

> Activate monitoring and verify it

## Outcome

Kepler runs [two opt-in user timers](../../reference/repository-scan.md#kepler-recurring-reports)
for the four original repositories. They use the existing read-only ClamAV
definitions and local pre-fetched main refs. Running full daily snapshots also
checks unchanged content against updated signatures. Each inspection uses one
pinned revision per repository. No new credential or network fetch is needed.

The daily job runs at 06:30 UTC. The Sunday history job runs at 08:30 UTC.
The package remains rooted for garbage collection. The user manager has
lingering enabled. The service records the latest attempt for each cadence
separately from the last complete ClamAV result. A partial result cannot
replace the latter. Local files use mode 0600.

## Validation and revision

- RED — The two initial fixtures failed before the runner existed. A review
  then exposed two additional failing cases. An empty scan could look
  successful and a ClamAV process failure could skip Gitleaks.
- GREEN — The revised runner requires actual detection evidence and handles
  independent tool failures. All 22 repository scanner tests passed. Ruff,
  lint, formatting, documentation checks and systemd unit verification passed.
- Packaging — The first isolated package test exposed a missing integrity
  helper. Including it allowed the installed command to report all four
  disposable history targets. Only the Servarr label received credit for the
  eleven reviewed detections.
- Live — The first manual runs of both installed services completed. ClamAV
  scanned 1,988 blobs with no detections. Gitleaks returned 19 snapshot
  matches and 98 history matches across 11,296 eligible historical blobs.
  Each run included 11 reviewed matches. Counts overlap across modes.
  The revised package passed the same disposable history test before relinking.

## Limits and recovery

These observations do not establish credential validity, per-file Gitleaks
coverage or remote freshness between fetches. No automatic timer firing or
reboot was required for the manual checks. No source files are modified
by the scanner. Disable both timers and stop the instances using the linked
procedure to suspend collection. Keep the receipts private.

## Receipt write regression

A directory occupying the first history receipt's temporary path reproduced
an uncaught write error. The job now fails overall and still writes the next
repository's report. All 23 scanner tests passed after the fix.

## Remote freshness amendment

The first version used only local refs. The amended Kepler unit anonymously
fetches main into a separate private cache per cadence for the three public
repositories. No background job contacts private Servarr. Its main revision
still requires operator verification. Remote fetch failures now fail the
service while preserving local scan evidence. No credentials were provisioned.

The initial refresh cases failed before the coordinator accepted the flag.
Independent review identified a possible home-directory credential fallback.
The fetcher now sets an empty home location, resets credential helpers and
request headers, limits transport to HTTPS and disables hook execution.
The credential-isolation regression failed before the fix and passed afterward.
All three anonymous fetches succeeded with the packaged environment.
