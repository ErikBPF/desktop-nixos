# Kepler OpenCode startup

**Status:** Prepared for review. Cold boot pending.

> check why our opencode backends are not started

> fix

On December 22 at 18:56:04 both enabled services skipped their directory
conditions. The system journal recorded the ZFS mount at 18:56:05.
Starting the units after the mount restored both authenticated /api/info
responses with PIDs matching systemd.

The Kepler module in `modules/hosts/kepler/devtools.nix` orders Erik's
user manager after the optional mount. Wants and After preserve recovery
login if the mount fails. All Erik's user services can wait for that job.
Existing database guards remain in force.

[The module scenario](startup.feature) maps to
`ErikProfile.test_kepler_waits_for_fast_before_starting_user_services`
in `tests/erik-profile/test_profile.py`. The first assertion failed on
missing fast.mount. The first repair shadowed the template overrides.conf.
The original test checked the built unit tree for that collision and checked
the dependencies in opencode.conf. All 11 profile tests passed locally.
Lint, formatting, dry build and local Kepler build passed. The remote
builder rejected an unsigned monitoring unit, so validation used local
builders. systemd-analyze verify loaded both drop-ins and retained
OOMScoreAdjust=0.


After a normal reboot compare the mount and user manager timestamps and
verify both authenticated endpoints. If the pool failed, restore it before
starting both services manually. Roll back using the previous generation.

## December 27 recurrence

> check why my opencode ow and ol banckend are not started

> do imediate and prepare permanent

On Kepler, the boot journal showed both checks skipped at +11.032 s
and /fast mounted at +12.707 s. The running user manager lacked the
fast.mount ordering. After a manual start, authenticated /api/info
returned systemd's MainPID for homelab (4096, 43268) and dataplatform
(4097, 43292). The existing candidate remains undeployed.

Revalidated on 2a4365d5. All 11 profile tests passed with local builders
(max-jobs = 3) after a remote signature rejection and disabled local jobs.
Lint, Kepler dry build and the changed module's formatting passed. The
repository formatting check flagged nine unrelated files. The PR branch starts
at dac6a6fb. No generation was activated.

## December 28 CI review

The full system unit tree passed locally but pulled every Home Manager
dependency into CI. Codeberg returned HTTP 504 for nvim-lint. The profile
test now checks evaluated systemd units for a generated instance override
and builds the registered drop-in package to check its path and directives.
All 11 profile tests passed. Before deployment, inspect the full
`environment.etc."systemd/system".source` output for conflicting
`overrides.conf` files from other packages. The runtime change is unchanged.
