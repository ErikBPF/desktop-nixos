# Authentik config-manager overlap

Use `just rotate-authentik-iac-token` only after explicit approval. Run
from a trusted clean checkout with Python and PyYAML during an exclusive credential maintenance
window. Confirm the deployed token matches the only occupied slot for the
service account. The API check proves account identity, not slot identity.
The two slot names are the original managed identifier and its -b variant.
A missing, expired or ambiguous starting token needs separate recovery.
The model requires more than 24 hours left on the managed token.

The command verifies the stored credential through the
[Authentik user endpoint](https://api.goauthentik.io/reference/core-users-me-retrieve/).
It locks the service account while preparing a second token and tests it
before replacing only the encrypted token entry. A worker timeout, transport
failure or SOPS failure can leave an occupied second slot. Stop and reconcile
both slots against the encrypted store before retrying. Never clear a slot
based on age alone. The lock only coordinates writers following this procedure.

Review and deploy the encrypted change separately. Reconcile the IaC
write-only mirror version in components/openbao/modules/authentik-config-manager,
refresh stale Harbor provider handoffs, and verify a real authenticated
consumer operation. Confirm at least 24 hours of healthy overlap before
requesting retirement of the exact old token. Until then, retain the verified
old token and its encrypted revision for rollback. The OpenBao reader has
an independent expiry. This procedure never retires it or the previous token.

The [offline scenarios](../../../scripts/authentik-rotation.feature) run via
`pytest -q tests/harbor-iam-preflight/test_authentik_overlap.py` with
disposable age/SOPS keys and synthetic API and worker responses. They do
not prove live database locking, permissions, reachability or consumer access.
