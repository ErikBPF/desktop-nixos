# December 17 history review

> continue

## Outcome and scope

After the snapshot review, 79 of 98 historical detections still needed
triage. Review identified 75 false positives across older blob versions.
The local Kepler scanner can now distinguish them from the four remaining
historical matches. Keep those four visible for separate credential review.

| Repository and revision | Previously unreviewed | Evidence for additional review credit |
| --- | ---: | --- |
| desktop-nixos f95282903 | 48 | 20 numeric Discord user allowlists, 15 synthetic PEM fixtures, seven migration prose matches, three commented hash examples, one public age key and two file integrity digests |
| homelab-iac a8131bc53 | 5 | Three signing key fingerprints and two public signing key object references in workflow fixtures |
| servarr f4fc4f7c2 | 26 | Five numeric Discord user allowlists, two firmware parser delimiters and 15 health checks that expand a runtime password variable |
| homelab-gitops 31d09cae3 | 0 | No detections |

Fifty hits matched previously reviewed complete lines under the same
repository, eligible file path and rule. For the others, review checked the
numeric ID lists, literal variable expansions, public key format, commented
examples and the use of the two digests as expected SHA-256 file hashes.
No credential was tested against a service.

## Controls and verification

Each history-only entry pins repository, full blob SHA-256, rule and exact
coordinates. The scanner still reports raw totals. No change to CI policies,
snapshot classification, path eligibility or alert routing. A matching
historical blob reintroduced at the tip still needs snapshot review.

The new test failed before implementation. All 33 repository tests passed
afterward, including changes to bytes, mode, repository, rule and coordinates.
Directory mode cannot establish complete coverage. An old match can appear
in multiple versions of a file.

The isolated package retained all 19 daily and 98 historical raw matches.
Daily unreviewed counts stayed at zero. The four remaining history entries
match existing Servarr historical exceptions by path, blob, rule and line.
None of the corresponding paths is present at the reviewed tip. This does
not establish whether old credentials have expired or been revoked.

## Rollout and recovery

Upgrade the standalone Kepler observer and check both cadences. A rollback to
the prior package restores the earlier classification. The resulting increase
in unreviewed counts can trigger an alert. No history rewrite or credential
change is part of this review.
