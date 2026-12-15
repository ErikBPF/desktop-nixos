# Gitleaks review for offline reports

**15 December 2026 UTC · desktop-nixos · b8e01f4e**

> lets only do scanning and monitoring for now. No actual behavior change
>
> continue with recomendation. How are we on te rest of merged monitoring?

## Outcome

The [offline scanner](../../reference/repository-scan.md) keeps all detections visible and classifies eleven known false positives in Servarr. The local snapshot and history reports use the repository label, SHA-256 of the entire staged blob, rule and exact span. An edit anywhere in a reviewed file requires a new review. No GitHub policy, CI gate, host service, schedule or credential changes.

## Evidence and review

- RED — The new snapshot command and exact-match classifier were absent. The two focused cases failed on the original scanner.
- GREEN — All 18 repository scanner tests passed. A changed digest, rule, repository or span leaves the finding open. An invalid metadata stream fails the scan.
- Live snapshot — Gitleaks 8.30.1 on 1,988 eligible blobs from desktop-nixos b8e01f4e, Servarr f4fc4f7, homelab-iac f85fde7 and homelab-gitops fb47871 reported 19 matches. Servarr accounted for 13, including all 11 reviewed matches. Desktop and IaC each contributed three. GitOps contributed none.
- History fixture — A disposable repository with only the six reviewed blobs reported 11 matches, 11 reviewed and no remaining findings. This checks the history mode on a bounded fixture. No full history rescan was performed for this change.
- Independent review — Restored the assertion on replaced history blobs and added fully reviewed, mixed, malformed and modified-file controls. Ruff, lint, formatting and documentation checks passed.

## Limits and recovery

Directory scans cannot prove per-file coverage. Eight remaining matches still need separate disposition. Keep both raw and reviewed counts when comparing reports. A scanner upgrade may change coordinates and reopen a match. Revert the scanner change to restore the previous history indicator. No service restart is needed.
