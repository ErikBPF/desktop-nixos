# Desktop windows: Kepler session attachments

**Status:** Implemented and locally validated 2026-11-28; deployment (`just home-switch endeavour`) and live acceptance pending.

## Outcome and why

Endeavour's sixteen desktop windows now attach Kepler's tmux sessions instead of
creating a local project tmux server. `w1`–`w8` stay on workspace 2 and
`l1`–`l8` stay on workspace 7. Bare `w1`/`l1` aliases attach the same sessions.
The human seed is in [behavior.md](behavior.md); the acceptance contract is
[workspaces.feature](workspaces.feature) and [test-contract.md](test-contract.md).

This removes the duplicate local session set. Kepler already owns the matching
`l1`–`l10` / `w1`–`w10` sessions, their compute directories and reboot
persistence (`modules/hosts/kepler/tmux-persistence.nix`).

## Changes

- `modules/desktop/_workspace-sessions.py`: `bootstrap`/`save`/`restore` are
  replaced by `attach`, which execs `ssh -t kepler` with
  `tmux new-session -A -s NAME -c REMOTE_DIR`. The remote command first rejects
  a missing project directory, so a broken `/fast` mount cannot silently create
  a session in the wrong folder.
- `modules/desktop/workspace-sessions.nix`: window services run
  `desktop-workspaces attach NAME`; the local `desktop-tmux` server,
  `tmux-save`/`tmux-save-shutdown` units, the `tmux-save` timer and the
  resurrect tmux config are removed. Project `launch shell|nvim|yazi`, `remote`,
  `recover`, backends and legacy Herdr servers are unchanged.
- Tests: workspace tests now bind the remote attach command and its directory
  guard; the Nix configuration test asserts sixteen window units, no local
  server/snapshot units, and the new `ExecStart`. `smoke.py` and its CI step are
  removed because the local tmux server it exercised no longer exists; Kepler's
  real-tmux coverage remains in `tests/kepler-tmux-persistence`.
- Docs: [umbrella-sessions](../../guides/umbrella-sessions.md) now names the
  Kepler attachments as the canonical entry points.

## Evidence and limits

- `python3 -m unittest tests/local-workspace-sessions/test_workspaces.py -v`:
  13 tests pass.
- `test_configuration.py`: 7 of 9 pass, including the new 16-window assertion,
  recovery triggers and backend isolation. Two tests build derivations and fail
  with `local builds are disabled (max-jobs = 0)`; this is the machine's build
  policy and unrelated to the change.
- `nix build ...toplevel --dry-run` exits 0 for `endeavour`, `challenger` and
  `kepler` (kepler imports the module with `enable = false`).
- `just lint`, `just fmt-check`, `just docs-check` pass.
- `just structure-check` fails on the pre-existing duplicate
  `flake.modules.nixos.kepler-development` registration; the same failure exists
  on an unmodified `origin/main` archive.
- Not verified: real SSH attachment from a graphical session, `/fast` mount
  failure on Kepler, and `just dry` (which requires sudo).

## Decisions

- `new-session -A` makes the window and alias paths idempotent. The Kepler seeder
  remains the authority for boot defaults; attach never starts a local server.
- Kepler keeps ten default names per project; the desktop binds eight.
- Local `w1`/`l1` sessions that are running at activation are not killed. They
  remain on the old local server until the user retires them.

## Risks and recovery

Each window depends on Kepler reachability and the deployed SSH key/known-hosts
entry; a failure is visible in the window with no silent local fallback. Roll back
the module revision and redeploy to restore the previous local-session behavior;
running Kepler sessions are unaffected either way. Closing a window detaches the
tmux client and leaves the remote session running.
