# Keep recovery replies in the firing thread

Seed from 2026-12-30

> do fixes on subagents. Also create a subagent to improve argus flow

Discovery was running the same alert-dedupe module as desktop-nixos
`2967e5ba`. Its Discord adapter rejected every notification containing
a resolved instance. That split the recovery from its investigation and
left the original without the recovery marker the reconciler needs.

The [recovery scenario](argus-dedupe.feature) covers the Discord adapter
in `modules/hosts/discovery/hermes-plugins/alert-dedupe/__init__.py`. Reuse
requires a webhook notification, one rule, complete parsing, and a single
open, unlocked thread under the same parent for every episode. A firing
after resolution starts separately. Keep the existing reconciliation
policy for archival, including human replies and pinned messages.

The adjacent `python3 selftest.py` failed first on split partial and full
recoveries and then on ambiguous rule links. The self-test then passed, along with
`python3 tests/argus-security/test_argus.py`, `python3 tests/argus-reconcile.py`,
`just lint`, `just fmt-check` and `just dry discovery` from the repo root
(15 security checks and a dry build only).

Offline replay of 299 Grafana notifications found matching threads for 111
full and nine mixed recoveries assuming all previous threads remained open.
These are routing candidates. Actual Discord availability, delivery and
archival need post-deploy verification. Revert the plugin change to restore
separate recovery threads. The ledger format is unchanged.

## Review and revision

Review of draft tree `6980835f` reproduced a fallback writing the wrong
thread ID into the ledger. The grouped self-test failed with “fallback
changed the ledger”. The shared parser now rejects mixed rule links,
incomplete groups and ambiguous start times before either routing or
updating the ledger. The same self-test passed after the fix. These
are direct Python checks. There is no Gherkin binding for this scenario.
