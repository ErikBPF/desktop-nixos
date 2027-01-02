# Argus incident decisions

**Status:** review candidate, activation held
**Seed:** "lets check what type of action would be ok to give argus autonomous run power to fix" · "do open items"
**Owner:** desktop-nixos (plugin, runner, config), discovery host

## Destination

The approved workflow replaces autonomous restarts with one owner decision.
Automatic status checks stay read-only. Other fixes remain recommendations.

## In scope

- `status` on one allowlisted container (read-only).
- `restart_container` on one allowlisted container, gated by the alert-dedupe
  ledger saying the current episode is a repeat, a Discord owner decision, a fresh unhealthy check and a 30-minute
  per-target rate limit.
- Audit line per executed action; tool errors reported, never raised.
- Allowlist v1: `prowlarr` on `discovery` only.

## Out of scope

Unit restarts, cross-host actions, Argo/Terraform/Vault writes, deletes,
backups, package upgrades, DB operations, shell access, and any parameter taken
from alert text. Those stay T2 (human) or T3 (never) per the one-pager.

## Control points

| Control | Where |
|---|---|
| Action enum | plugin schema (`ops_fix`) |
| Platform scope | `known_plugin_toolsets` keeps it off webhook/telegram |
| Target allowlist | `/etc/ops-fix/allowlist.json` from Nix |
| Rate limit | runner state, 1800 s per target |
| Audit | `/var/lib/ops-fix/audit.jsonl` |
| No shell | argv lists only; `shell=True` absent |
| Fail closed | unknown action/target → `ok:false` |

## January 1 handoff

> lets try to include in our hemes argus flow a ntfy button and/or a discord button for use ti give permission, refuse or give option for agent to fix incident

> continue. Also lets make those come via ntfy. Lets also explore adding a checkmk instance to our env with sensible starting defaults based on our env. Evoke a subangets to to a repo and fleet grounding to recomend

Only the owner in the original incident thread may choose Approve once,
Refuse or Diagnose within five minutes. Diagnose returns Docker status only.
A single repeated Grafana container-unhealthy instance must explicitly name
Discovery and Prowlarr. The host checks the Argus process identity and trusts
its Discord adapter for the actor. A lost response is an unknown outcome.
Inspect the audit before considering another intervention.

The private ntfy topic `argus-incidents` carries a fixed message and a Discord
link. The link cannot approve. No public callback or inbound webhook is needed.
The existing phone subscriber receives read access only. The publisher uses
a separate credential. No changes to Conduit push credentials are needed.

### Deployment hold

After approval for credentials, use the GitOps owner handoff and
`just bootstrap-argus-ntfy-runtime` in homelab-gitops and
`just seed-argus-ntfy <handoff>` here to create the bcrypt record and
publisher password respectively. Verify both before removing the single
private handoff. Never pass a credential as a command argument. Activate the
staged ntfy configuration in a separately reviewed GitOps change. Check the
ACL and the reviewed SWAG pin before switching Discovery. Subscribe to
`argus-incidents` on the private ntfy server using the existing phone account.
Do not send a production test notification or approve a restart during preview.

For rollback, disable the tool or stop the runner first. Reverting to the
previous runner alone restores the direct restart protocol. Remove the private
topic and publisher separately. Preserve the cooldown and audit directory.
