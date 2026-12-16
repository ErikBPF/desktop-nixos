# Desktop shell cutover

The [request](behavior.md) covers the three hosts that import both desktop
profiles. Preserve Challenger's generation 9 layout and the generation 8
lock fix. Keep Rofi, Cliphist, Hypridle, Hyprlock, Stylix and the existing
host power and monitor policies. Use one notification owner and one
wallpaper renderer. Do not enable weather or force twelve workspaces.

## Verify the branch

```sh
just lint
just fmt-check
just structure-check
just docs-check
pytest -q tests/hypridle tests/hyprland-startup tests/hyprland-navigation tests/dendritic-structure
nix eval --json .#nixosConfigurations --apply "$(cat tests/noctalia-desktops/check.nix)"
just dry challenger
just dry endeavour
just dry pathfinder
```

## Roll out one host at a time

After deployment authorization, record each current system generation and
revision. Review the full change from the running host, including package
updates. Challenger's pilot used Noctalia 5.6.0 and older fleet pins. Check
for local Noctalia settings that override the managed TOML.

**Use an attended boot for the first migration.** Restarting the old Hypridle
service while it owns Hyprlock can leave the compositor locked without a
working password prompt. Save work and arrange a normal shutdown or reboot
with the operator. A fresh login also prevents the old Mako service retaining
the notification bus.

1. Recheck Challenger with `just deploy-rs-preview challenger`, then stage
   `just deploy-rs-boot challenger`. Verify after the attended reboot.
2. On Endeavour itself, run `just boot endeavour` from the same revision.
   Endeavour has no deploy-rs node. Reboot and verify before continuing.
3. Coordinate Pathfinder with the merge. Its automatic switch tracks
   `main` at 05:00 local time with up to 15 minutes of jitter. Check the
   actual timer and last run. Schedule the attended cutover after that run.
   Use `just deploy-rs-preview pathfinder` and `just deploy-rs-boot pathfinder`.
   Reboot and verify before landing. Finish landing before the next scheduled
   switch so the old branch cannot undo the migration. If the window is
   unavailable, defer the cutover and merge.

## Acceptance and recovery

From each fresh graphical login, check `systemctl --user is-active noctalia
hypridle cliphist`, `noctalia config validate`, `noctalia msg status`,
`hyprctl configerrors` and `busctl --user status org.freedesktop.Notifications`.
Noctalia should own notifications. QuickShell, Mako and awww must be inactive.
Check the three groups, hidden empty workspaces, panels on Super+C/G/O/Y,
Rofi on Super+D, clipboard on Super+Shift+C and the wallpaper on each output.
Verify the five-minute idle lock and unlock locally. Challenger and Endeavour
must have no Suspend action. On Pathfinder, verify that Suspend uses
`systemctl suspend` and that the machine resumes normally.
While locked, Hyprland's `hyprctl -j locked` should agree with a running
Hyprlock process outside the Hypridle control group.

If a check fails, stop the rollout. Boot the recorded prior generation from
the boot menu and verify its shell and lock. Coordinate any Pathfinder revert
with the same upgrade timer. Keep the previous generations until acceptance.
