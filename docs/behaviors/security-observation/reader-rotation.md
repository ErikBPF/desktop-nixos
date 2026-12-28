# Prepare reader rotation on the trusted writer

This is a supervised first step. Keep the fleet SOPS key off unattended
workers. Keep PR publication independent of the readers being repaired.
Obtain explicit authority for each issuance and separate approval for
retirement. Use one trusted controller account with a persistent private
home, a clean checkout of the reviewed revision and an exclusive write
window. Different controller accounts or machines do not share holds.

Supply the dedicated short-lived issuer token through a protected pipe to
`just --no-dotenv prepare-reader-rotation <alias>`. Never use a token in
arguments or a shell history. The operator must verify the scoped policy
allows only reading the exact RoleID, looking up SecretIDs and issuing an
additional SecretID for this role. The helper does not inspect token policy.
Use kepler-reader or endeavour-reader for a 30-day reader and harbor-discovery,
harbor-kepler or harbor-endeavour for a 90-day reader.

The writer checks the stored credential against the issuer. It accepts a
remaining lifetime over 24 hours and at most ten days, with the expected TTL and
unlimited uses. It refuses expired credentials and does not use aggregate
expiry as evidence. It records an exclusive hold before issuance, verifies
the replacement and checks that only the selected encrypted field and SOPS
metadata changed. An unsuccessful command is never an instruction to retry.

## Recovery and retirement

Check for an unresolved per-alias hold under the controller's private
~/.local/state/openbao-reader-rotation directory. After a timeout or failed
save, reconcile issuer records and the encrypted store privately. Never
blindly remove the hold, rerun from another machine or bulk-revoke IDs.
An unpersisted issuance may need separately authorized targeted cleanup.
Legacy Discovery recovery and the pilot reserve the same durable hold before issuance. The legacy bulk bootstrap recipes refuse populated roles. Do not schedule
them or the legacy manual root-backed recovery entrypoints.

Publish just the encrypted candidate for review. Verify the reviewed
generation before switching. Force fresh authentication by both Erik clients
or verify an authenticated image pull for each Harbor consumer. Challenger
still consumes Endeavour's reader. Verify both until an independently enrolled
Challenger identity has passed its own pull test. Recheck the old deadline at activation. If a full day of overlap cannot be assured, stop for supervised recovery. Keep the old generation
through 24 hours of observed health. On failure stop and roll back only to a
confirmed valid, uncompromised credential. Retire only the verified previous
accessor with separate approval, or track natural expiry. Only then archive
the corresponding hold privately. No timer, activation or retirement is
installed by this change.

[Reader scenarios](../../../scripts/reader-rotation.feature) run through
`python3 tests/reader-rotation.py` and
`python3 -m unittest discover -s tests/harbor-publisher-bootstrap`.
