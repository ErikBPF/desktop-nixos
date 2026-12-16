# Desktop shell phaseout

Prepared on `feat/noctalia-desktops` from `1069a8cf`. The [request](behavior.md)
extends the Challenger pilot to Endeavour and Pathfinder. This branch is a
deployment candidate. No live switch, publication or merge is part of preparation.

The desktop profile now selects Nixpkgs Noctalia and its graphical-session
service. A [shared TOML file](../../../config/noctalia/config.toml) holds the
three groups and Tokyo Night colors. Home Manager generates the session
actions and per-user wallpaper path. Hypridle launches Hyprlock in a separate user
service so a configuration reload can leave the locker running. Rofi and
Cliphist retain their shortcuts. Existing monitor assignments, power policy
and editor QML support stay in place.

The implementation removes the custom QML, polling and IPC scripts, wallpaper
units, Mako and wlogout modules, package entries, overlay and direct flake
input. Two pinned Kepler recovery flakes still reference QuickShell in their
own dependency graphs. Changing those would alter historical recovery inputs.

## Evidence and limits

The [desktop check](../../../tests/noctalia-desktops/check.nix) initially failed
on Noctalia enablement. The Hypridle regression failed on the missing
independent service. Both passed after migration. The initial TOML matched
Challenger generation 9 after parsing and passed the pinned 5.7.0 validator.
The live pilot used 5.6.0. These checks establish configuration parity only.
Fresh login, notification ownership and locking still need verification on each
host. Suspend and resume need verification on Pathfinder only.

Independent review of the first draft (patch ID
`c7ab5d2d4d61193d6e70ba40859f880a0f14839d`) identified Pathfinder's automatic
switch and Endeavour's local-only activation. The [rollout and recovery
procedure](test-contract.md) incorporates both. Keep Pathfinder's first
switch attended and coordinated with merging to avoid repeating the pilot's
orphaned lock or reverting to an older shell at the next scheduled update.

## CI registration

The [first contracts run](https://github.com/ErikBPF/desktop-nixos/actions/runs/49864604200/job/153658367943)
rejected the unregistered test directory. The failure reproduced locally.
The contracts job now evaluates the three desktops and also runs when only
the Noctalia TOML changes. The repository hygiene suite and the new Nix
command passed locally.

## Suspend review

The [review of 912f9b6a](https://github.com/ErikBPF/desktop-nixos/pull/645#issuecomment-7782766537)
identified a command that depended on hibernation. All three desktops boot
with `nohibernate`. Challenger and Endeavour also disable suspend through
the always-on profile. The new action-list assertion failed on Challenger's
extra menu entry. It passes with the menu derived from `AllowSuspend`.
Only Pathfinder offers `systemctl suspend`. No host sleep policy changed.
