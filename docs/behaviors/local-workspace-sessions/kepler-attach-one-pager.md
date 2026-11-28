# Desktop windows: Kepler session attachments

**Status:** Implemented and locally validated 2026-11-28 (PR #592 review fixes included); deployment (`just home-switch endeavour`) and live acceptance pending.

## Outcome and why

Endeavour's sixteen desktop windows now attach Kepler's tmux sessions instead of
creating a duplicate local project set. `w1`–`w8` stay on workspace 2 and
`l1`–`l8` stay on workspace 7. Bare `w1`/`l1` aliases attach the same sessions.
The human seed is in [behavior.md](behavior.md); the acceptance contract is
[workspaces.feature](workspaces.feature) and [test-contract.md](test-contract.md).

Kepler already owns the matching `l1`–`l10` / `w1`–`w10` sessions, their compute
directories and reboot persistence
(`modules/hosts/kepler/tmux-persistence.nix`).

## Changes

- `modules/desktop/_workspace-sessions.py`: `bootstrap`/`save`/`restore` are
  replaced by `attach`, which execs `ssh -t kepler` with a remote script that
  waits through the queued `inactive` and `activating` states of
  `kepler-tmux-defaults.service` (120 s bound, prompt failure on `failed`),
  validates the project directory, always starts the managed
  `kepler-tmux.service`, and runs `tmux -N new-session -A -s NAME -c REMOTE_DIR`.
  Always starting joins a restart already in progress and aborts on failure.
  `-N` prevents an unmanaged server from racing Kepler's snapshot restore.
- `modules/desktop/workspace-sessions.nix`: window services run
  `desktop-workspaces attach NAME`. Local Kepler targets are now explicit
  `remoteHomelabDirectory` / `remoteDataplatformDirectory` options, independent
  of the local checkout path.
- `desktop-tmux` remains only as a not-started migration unit with
  `X-SwitchMethod = "keep-old"`: `sd-switch` stops removed units, which would
  kill the live local panes before the user retires them. No window requires it,
  it has no install target, and the `tmux-save` units, timer and resurrect
  configuration are removed.
- Tests bind the remote command, the readiness wait, the migration unit and the
  remote-target override; `smoke.py` and its CI step are removed because its
  local server is retired. Kepler's real-tmux coverage stays in
  `tests/kepler-tmux-persistence`.
- Docs: behavior contract, one-pager, umbrella sessions guide, index.

## Evidence and limits

- `tests/local-workspace-sessions/test_workspaces.py`: 17/17 pass, including
  the queued→activating→active wait, prompt `failed` exit, directory check
  after readiness, start-before-attach even when the socket responds, and a
  failed managed start aborting the attach.
- `test_configuration.py`: 10/10 pass, including the sixteen-window assertion,
  the migration unit, absent save timer, and unchanged remote targets when the
  local homelab checkout is overridden to `/srv/homelab`.
- `nix build ...toplevel --dry-run` exits 0 for `endeavour`, `challenger` and
  `kepler` (kepler imports the module with `enable = false`).
- `just lint`, `just fmt-check`, `just docs-check` pass.
- `just structure-check` fails on the pre-existing duplicate
  `flake.modules.nixos.kepler-development` registration; the same failure exists
  on an unmodified `origin/main` archive.
- Not verified: real SSH attachment from a graphical session, Kepler's
  restore-race timing, `/fast` failure on Kepler, and `just dry` (needs sudo).

## Decisions

- The managed server is the only attach target. The desktop waits for Kepler's
  boot defaults and never starts a server itself.
- Remote directories are options with Kepler-path defaults, not paths derived
  from the local checkout.
- Kepler keeps ten default names per project; the desktop binds eight.
- Running local `w1`/`l1` sessions survive activation on the migration unit.
  Users can attach them with `tmux -L workspace-desktop attach` and retire them
  when the old work is done.

## Risks and recovery

Each window depends on Kepler reachability and the deployed SSH key/known-hosts
entry; a failure is visible in the window with no silent local fallback. Roll
back the module revision and redeploy to restore the previous local-session
behavior; running Kepler sessions are unaffected either way. Closing a window
detaches the tmux client and leaves the remote session running.
