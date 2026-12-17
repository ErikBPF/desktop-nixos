# December 17 snapshot review

> merge both and continue

## Outcome

Kepler's daily run reported 19 Gitleaks matches. Eleven had already been
reviewed. The eight remaining matches below are false positives at the
listed revisions. None requires a credential change.

| Repository and revision | Evidence | Count |
| --- | --- | ---: |
| desktop-nixos 3e71173ce | The Discord setting contains only numeric allowed user IDs. The migration text is prose about prerequisites. The Kindle test uses a synthetic string between PEM delimiters. | 3 |
| homelab-iac a8131bc53 | The provider lock names a signing key fingerprint. The Authentik configuration and security workflow fixture refer to the same public signing key object UUID. The workflow separately checks an unlisted variant. | 3 |
| servarr f4fc4f7c2 | The Discord setting contains numeric allowed user IDs. The DNS guide uses a placeholder in its example authorization header. | 2 |
| homelab-gitops 31d09cae3 | No snapshot detections. | 0 |

## Scope and evidence

The classifier checks the repository, exact SHA-256 digest of the entire
staged blob, rule and coordinates. It never excludes a path or skips scanning
a blob. Raw matches remain counted. An edit anywhere in a file invalidates
review credit, even if the matched text is unchanged.

The new fixture failed before implementation. All 32 repository tests
passed afterward, including controls for a different repository, changed
digest, changed rule, shifted coordinates and neighboring findings.
An isolated packaged scanner run reproduced the 19 snapshot matches and
classified all 19. The history run retained all 98 detections and gave
review credit to 19, leaving 48 in desktop-nixos, five in homelab-iac and
26 in Servarr. These are matches across blob versions, not a count of
distinct credentials. No matched text was saved in the report.

## Limits and recovery

History includes earlier versions that require their own review. Directory
mode cannot prove complete coverage. This change affects only Kepler's local
reporting. Restore the previous observer package to withdraw the new review
credit. A rollback can increase the unreviewed count and trigger an alert.
