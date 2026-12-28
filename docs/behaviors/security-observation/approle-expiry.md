# Discovery AppRole expiry monitoring

Discovery runs the [pinned collector](https://github.com/ErikBPF/homelab-iac/blob/61148e6c5ad92579b48fbc88b1f8ee3ad4b2c8d0/scripts/approle-expiry.py) after boot and every six hours. The separate pin leaves the drift runner unchanged. Keep the textfile directory owned by root at 0755. Run `python3 -B tests/approle-expiry.py` to check the [service contract](../../../modules/hosts/discovery/approle-expiry.feature).

The dedicated seven-day periodic token has only the discovery-approle-expiry-observer policy. For each of the collector's 13 named roles, grant list on its secret-id endpoint and update on secret-id-accessor/lookup. Grant update on auth/token/renew-self. Exclude the default policy, wildcards, data reads and issuance. Changes to the role list require a matching ACL review.

The service renews before polling. A failed renewal stops publication. Check the timer, service result and collection timestamp. If renewal has lapsed for seven days, obtain explicit approval for a replacement. Store only its encrypted value under openbao-expiry-observer in SOPS and deploy through a reviewed revision. Never install a bootstrap credential.

Verify a fresh collection timestamp, positive counts and future expiry for the six required readers in Prometheus before enabling alerts. Expiry is the earliest listed deadline. Confirm the installed generation separately before rotation.

On rollback remove Grafana rules first, revert the deployment, verify the timer is absent and remove the stale textfile. Withdraw the observer identity and policy with explicit authorization. A Git revert alone does not withdraw access.

Only a completed HTTP 200 renewal permits collection. Redirects, denials
and incomplete responses leave the prior timestamp in place. Check
`systemctl show approle-expiry -p Result` and the timer's next run. After
a transient failure, verify that the next successful run advances
`homelab_approle_collection_seconds`. The independent stale-data alert
fires after a day without publication. A successful renewal cannot repair
an expired token. Follow the replacement procedure above in that case.

For overlapping IDs, compare the installed RoleID and SecretID privately
with the reviewed encrypted generation. On the trusted controller, use
approved exact-role lookup access to verify that generation's expiration
and match its accessor against the inventory. Report only counts and
deadlines. Other IDs can still have consumers. Never infer disuse from age.
The [rotation procedure](reader-rotation.md) uses the actual expiration.
OpenBao caps the configured SecretID lifetime at the auth mount's maximum
lease TTL. On December 28, 2026 that cap was 2,764,800 seconds (32 days)
even for Harbor roles configured for 90 days.
