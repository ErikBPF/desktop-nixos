# Laptop startup and fallback

**Status:** PL 2 · IP 2 · RV 2 · implemented locally, rollout pending · 2026-12-14 · desktop-nixos

> check how we could improve our development profile and our (endeavour/challenger as a "thin client" and kepler as workstation) flow

> we need to be able to fall back to local development if kepler is not available. We need to keep opening the windows on startup, but this process can be improved, feeels slugshy now. Also check why our startup gets up to 90 secconds stuck due to some modules being needed. Run a /rv on recomendations after and show a new updated list

> do a /pl, /ip, /rv and then start implementing with subagents

> continue implementations

> continue. Check why our opencode session history is not showing up in ol and ow

## PL · decisions

The [boot audit](https://github.com/ErikBPF/homelab/pull/134) traced two 90-second waits to failed Codex plugin downloads and Home Manager cleanup. Keep activation offline, retain system timeouts and open all 16 windows at login. The [scenarios](resilience.feature) extend [remote routing](workspaces.feature). They are unbound examples. Real login targets of two seconds to first shell and five seconds for both grids remain unmeasured.

## Use on Endeavour and Challenger

Before an outage run `desktop-workspaces prepare-local`. It copies committed files from the two Documents repositories into missing `~/Projects/nstech/dataplatform` and `~/Projects/erik/homelab` clones. It leaves existing destinations alone. New clones have no remote. Add trusted remotes and required siblings separately.

Run `desktop-workspaces check-local` to inspect branch, revision and dirty state. This does not check freshness or dependencies. Warm project environments and verify an offline edit, build and commit. Recovery itself never creates checkouts.

| Shortcut | Action |
|---|---|
| Super+Shift+R | Retry missing Kepler windows |
| Super+Ctrl+R | Run `desktop-workspaces recover-local` for missing slots |
| Super+Shift+T | Open an ordinary local terminal |

Existing windows retain their sessions. Close disconnected SSH windows before reusing their slots. If login recovery is busy, retry when it finishes. Look for `LOCAL` and the hostname in tmux. Launch editors and standalone agents inside these shells. Editor shortcuts retain their Documents paths. From either fallback tree, `ol` and `ow` refuse to redirect to the auto-approving backend. Commit on a separate branch and reconcile through Git. Bare `sk` and session aliases stay remote.

Kepler retains persistent OpenCode services without graphical session packages or window units. Leave `homelab.desktopWorkspaces.onDemandBackends` off until an outage drill passes. When enabled on a laptop, the first `ol` or `ow` starts its project service. The wrapper verifies the listener and authenticated response before launching the client. A started service stays running.

## IP · verification

Run from the repository root with Nix inputs available. On remote-only builders, realize the OpenCode wrappers before tests that disable builders.

1. Run `pytest -q tests/codex-ui && echo activation-ok` with network namespaces available. The evaluated URL hook failed offline. A local marketplace containing the pinned input passed clean, repeat and failed-registration migration checks.
2. Run `python3 -m unittest discover -s tests/local-workspace-sessions -p test_workspaces.py && echo grid-ok`. Event wakeups replace routine polling. Batched layout calls reduced simulated instantaneous recovery from 68 helpers to 54. Confirm focus, balanced splits and actual mapping times during rollout.
3. Run `python3 -m unittest discover -s tests/local-workspace-sessions && echo workspace-ok`. The old client rejected explicit recovery. Both clients now share shortcuts. A separate tmux server preserved the shell PID across a disposable detach and reattach.

## RV · evidence and limits

Independent review exposed silent redirection, a busy recovery lock and window restarts on activation. Regression tests failed before fixes. The module checker now distinguishes a Kepler recovery import from a second registration. A duplicate fixture still failed.

The second review reproduced a fallback worktree outside Projects reaching the Documents backend. Both wrappers now check the shared Git directory before starting a service. Disposable tests covered detached HEAD, existing destinations, disabled filesystem monitor hooks, and an unexpected listener receiving no credentials. All 51 workspace tests and 11 related tests passed. The on-demand probe also passed against an isolated OpenCode 2.2.1 process.

Kepler's December 14 reboot exposed separate home databases after the temporary bind mount disappeared. Backups passed SQLite checks. Restoring the bind restored both authenticated project lists. The [persistent store change](https://github.com/ErikBPF/desktop-nixos/pull/622) has separate review and rollout requirements. Keep the histories separate pending reconciliation.

Verify offline boot and a real outage on each client before removing any SDK or changing sync. No laptop checkout, activation or deployment changed. Roll back the affected generation on regression and preserve both sets of worktrees.

### PR review · December 14

[Review of the initial desktop changes](https://github.com/ErikBPF/desktop-nixos/pull/632) exposed two failures. Inherited Git settings bypassed the guard in a linked checkout. Both wrappers now discover the physical repository in a clean environment and refuse broken worktree metadata before contacting a service. An interrupted clone publication could also leave an empty destination. Linux no-replace rename now publishes the complete checkout atomically. Disposable tests cover retries and a competing empty destination. All 53 workspace tests passed after the fixes. The stack now targets main after #622 merged.

A second review found that Git could hide untracked work. With `status.showUntrackedFiles=no`, both the source warning and destination dirty report failed in a disposable test. Both commands now explicitly include untracked files in status without naming them. The regression passed and preparation still copied only commits.

Review also reproduced a nested repository masking the fallback worktree that contains it. The wrappers now check every enclosing checkout before contacting a service. The innermost repository still determines routing for ordinary worktrees.

### Fallback clone verification · December 16

Endeavour's first two fallback clones passed `desktop-workspaces check-local` but failed `git fsck --connectivity-only`. Git 2.56.1 left a dangling `refs/remotes/origin/HEAD` when preparation removed its temporary remote. The disposable preparation test reproduced the failure. Clearing the remote's default branch before removing the remote passed the test for both an ordinary branch and a detached checkout.

Preparation still skips existing destinations. Both newly created Endeavour clones passed connectivity checks after clearing only the dangling symbolic references. Their source commits matched and their worktrees stayed clean. These checks do not establish that dependencies are cached for offline builds.

Disposable copies of both clones accepted a file edit and a commit with Git network transports disabled. Both laptop dry builds passed. The broader workspace and GitHub routing suites hit a full Orion store, then passed with one local test build job (57 tests and 87 subtests). No laptop switched generations for this repair.
