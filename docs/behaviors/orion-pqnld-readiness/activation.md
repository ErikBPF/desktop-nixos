# Orion pqnld activation prerequisites

**Status:** prepared only; no activation or rollback executed.

Before activation, review the complete effective Orion configuration diff. This
PR changes an existing module; a full-host switch can include other changes
from its base. Re-run owner lint, formatting, documentation and Orion dry-build
gates after any rebase.

The standing unmanaged `pqnld-decisions.service` must still exist, retain its
observed command and `After=strata-flash-next.service` ordering, and be enabled.
This slice installs a required-dependency link to that unit; it does not package
or take ownership of pqnld itself. Confirm its existing executable, descriptor
and model directory remain available.

For the first adoption of the declared Flash Next service, follow the
[existing activation procedure](../argus-flash-next/one-pager.md#activation-and-recovery).
It requires `just retire-orion-ai-models` while the old unit still exists and
reconciliation of any unmanaged service `.backup` collision without deleting
the backup. Keep the retired competing stack stopped.

After those prerequisites and rollout authorization, use:

```sh
just switch-orion
just restart-orion-flash-next
```

The restart recipe reloads user-systemd and restarts Strata. Home Manager does
not automatically start these user services. Verify the declared Strata unit
resolves into `/nix/store`, pqnld's effective `Requires` and `After` include
Strata, and its `.requires` link exists. Require Strata health to report the
loaded official model; then require pqnld's new startup journal to report
`readout=lettered` and a real typed decision through LiteLLM to succeed. Process
state, `/healthz`, and catalog listing alone do not satisfy that check.

For rollback, prepare a reviewed source reversal of this module change, rerun
the owner gates, and use the same switch and restart recipes. Verify Home
Manager removed the new dependency link and restored the prior unit settings.
This restores the prior startup behavior, including its known startup race;
it is not a repair for the pqnld implementation. Preserve model/session data,
backups and the retired-stack stop state. Do not hand-edit either remote unit
or roll back unrelated host configuration to undo this slice.
