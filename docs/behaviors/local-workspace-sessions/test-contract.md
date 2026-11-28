# Desktop workspace sessions: test contract

**Status:** Local sessions replaced by Kepler attachments on 2026-11-28. The earlier independent-local-session behavior (2026-09-12) and tmux-resurrect persistence (2026-09-20) are retired. Kepler owns session creation, cwd and reboot persistence.

Source: [human seed](behavior.md), [decision and plan](../../proposals/2026-09-12-local-workspace-sessions.md),
and [scenarios](workspaces.feature). The latest user correction supersedes the
local tmux server and its snapshots. Keep the original seed and current live work
intact.

## Public seams

- `desktop-workspaces attach SESSION`, `recover`, `remote`, and
  `launch shell|nvim|yazi`.
- Config: existing project/root/workspace mapping, per-project window `prefix`/`count`,
  separate local checkout and Kepler `remoteHomelabDirectory` /
  `remoteDataplatformDirectory`, plus the internal `projects` projection.
- `python3 -m unittest discover -s tests/local-workspace-sessions -v` binds behavior
  and evaluated Nix configuration. No Gherkin parser or new test framework.

## Examples and invariants

| Scenario | Input | Observable result |
| --- | --- | --- |
| Attach by name | `w1`/`l1` alias or window unit | One `ssh -t kepler` running `tmux -N new-session -A -s NAME -c REMOTE_DIR` |
| Existing work | Existing exact named Kepler session | Attach preserves its processes, layout and starting folder |
| Missing session | Name absent on Kepler | Created once in the project compute directory |
| Restore race | Kepler boot defaults queued, activating or failed | Wait through queued/activating; fail promptly on failed; directory check runs after readiness; never start an unmanaged server |
| Concurrent windows | Two windows, managed service already starting | Both run `systemctl --user start`; it joins the running job and returns only after restore; a failed start aborts before attach |
| Missing directory | Remote project directory absent | Fail before tmux commands; do not create repos or silently use another root |
| Remote target | Local checkout moved or overridden | Kepler path stays at the configured compute directory |
| Routing | IDs 2–4, 5–12, negative/special/outside | Work root, lab root, previous behavior respectively; mapped Yazi receives root directly |
| Recovery | Login/shortcut repeated or concurrent | Same sixteen frontend unit names; one window per unit; no application restart |
| Application exit | Window closes | Kepler session persists; no local copy or restart |
| Safe transition | Existing four Herdr backends | Same unit names and keep-old; old attachment clients may close, backends survive |

Readiness and persistence belong to Kepler (`kepler-tmux-persistence`): the
managed server, snapshot restore and `l1`–`l10` / `w1`–`w10` boot defaults are
tested by `tests/kepler-tmux-persistence`. The desktop waits through the queued
`inactive` and `activating` states of `kepler-tmux-defaults.service` for a
bounded 120 s and fails promptly on `failed`. It then validates the directory
and always runs `systemctl --user start kepler-tmux.service`. A start on an
active unit is a no-op. A start on an activating unit joins the running job and
returns only after the restore finishes. A failed start aborts the attach. The
desktop uses `tmux -N` so it can never start a competing server.

Evaluated units must contain sixteen frontend services, no `tmux-save`/
`tmux-save-shutdown` units or timer, and one not-started `desktop-tmux` migration
unit. Home Manager's `sd-switch` stops removed units even when their old
`X-SwitchMethod` is `keep-old`, so keeping that unit definition preserves the
running local server and its panes through activation. The migration unit has no
install target and no window requires it, so it never starts at boot. Frontends
are PartOf `graphical-session.target`, never restart on close, and carry no local
`Requires`/`After` backend. Only Endeavour and Challenger opt in; Kepler imports
the module with `enable = false` for its backends.

`ssh` uses the fleet SSH config and deployed `~/.ssh/id_ed25519`; the remote
command validates the compute directory before `new-session`. The default tmux
socket is never touched locally, and no local project session is created,
copied or restored.

## Limits and verification

Live acceptance requires Kepler reachable and `/fast` mounted; an unreachable
host fails visibly in the window, with no local fallback. Kepler's own boot
seeding means the first attach after boot may create a name that the seeder has
not reached yet; the attach is idempotent either way. Local `w1`/`l1` sessions
that are still running at activation stay on the migration server until the user
retires them (`tmux -L workspace-desktop attach`).

Required checks: focused tests, `just lint`, `just fmt-check`,
`just docs-check`, `just structure-check`, and the Endeavour dry-build. No local
full-flake check. Rollback restores the previous module revision; a running
Kepler server and its sessions are unaffected.

## Initial placement follow-up

- Keep Hyprland's default dwindle layout; remove the custom Lua grid.
- During initial startup on an empty project workspace, open windows sequentially.
  Before each additional window, focus the largest existing tile and use native
  `hyprctl dispatch 'hl.dsp.layout("preselect r")'` (or `d`) to split its longer dimension.
- Eight initial windows form a balanced arrangement; subsequent closes and opens
  follow normal dwindle behavior without fixed empty cells.
- Recovery preserves occupied workspaces and groups whose windows were moved
  elsewhere. Concurrent recovery is serialized with a runtime file lock.
- Window discovery is bounded; restore the previously focused window/workspace
  after initial placement, including failure paths.
- Existing monitor assignments and independent Kepler session identities survive.
