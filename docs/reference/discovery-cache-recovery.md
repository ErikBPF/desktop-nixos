# Discovery upgrade recovery

**Status** — Operator procedure for the unsigned NVIDIA firmware path reported
on 24 December 2026. It does not change trusted keys or signature policy.

When the remote builder no longer has the firmware, a copy from Discovery
can fail because the local store lacks a trusted signature. First run
`just dry discovery` and `just deploy-rs-preview discovery` at the reviewed
revision to build the closure. Check that the exact firmware has been built on
Orion and the NAR hashes match. Orion signs local builds through
[its cache module](../../modules/services/nix-cache.nix).

From the operator checkout, import only the signature for this store path
from Orion. Verify both trust and contents. Stop on any error. Do not apply
this command to paths with a different hash.

```bash
set -euo pipefail
p=/nix/store/8si9yk1k613rsrq8c3krl7117pxs3iqv-nvidia-x11-580.196.07-firmware
expected=$(ssh orion "nix-store -q --hash '$p'")
test -n "$expected"
test "$expected" = "$(ssh discovery "nix-store -q --hash '$p'")"
ssh discovery "sudo -n nix store copy-sigs --substituter http://orion:5000 '$p' &&
  sudo -n nix store verify --sigs-needed 1 '$p'"
```

After reviewing the current main revision and its activation preview, check
the installed upgrade script and reboot window. Discovery can reboot between
05:00 and 06:00 local time. Only retry in daytime, well outside the window,
with no other deployment running. Allow the normal job to run its post-check.

```bash
ssh discovery 'case "$(date +%H)" in
  09|1[0-7]) sudo -n systemctl start nixos-upgrade.service ;;
  *) exit 1 ;;
esac'
ssh discovery 'systemctl show nixos-upgrade.service -p Result,ExecMainStatus'
```

Confirm a successful exit, unchanged boot ID and healthy services. If the
failure recurs for another input, investigate that specific derivation.

## Verify the nightly cache

On December 26, Orion's midnight GC removed both the NVIDIA output and the
aggregate firmware path after a successful warm. Discovery then failed while
sending the aggregate to Orion. The [cache builder](../../modules/services/nix-cache.nix)
now requests one output link at `/var/lib/nix-cache-builder/discovery`.
Nix protects the last successful system and its runtime references across
collections. A different revision or a build-only dependency can still miss.

After deploying Orion, let the scheduled warm and GC finish. On Orion, match the
`HEAD is now at` line with the Discovery success in the **same** run. A failed
warm can advance the checkout without changing the link. Compare that revision
with the one Discovery requested. The two paths below apply to this incident.
For a different build, use its expected firmware paths.

```bash
set -euo pipefail
cd /var/lib/nix-cache-builder
sudo -n journalctl -u nix-cache-builder --since "24 hours ago" -o cat \
  -g '^HEAD is now at |^:: discovery (ok|FAILED)'
systemctl show nix-cache-builder nix-gc -p Id,Result,ExecMainExitTimestamp
root=$(readlink -e discovery)
nix-store --query --roots "$root" | grep -Fx "$PWD/discovery -> $root"
paths=$(nix-store --query --requisites "$root")
grep -Fx /nix/store/8si9yk1k613rsrq8c3krl7117pxs3iqv-nvidia-x11-580.196.07-firmware <<< "$paths"
grep -Fx /nix/store/50bnlfy70wkn6f5wgrqc0y0w340vsdsh-firmware <<< "$paths"
df -h /nix
```

Check Discovery's next `nixos-upgrade.service` result and post-check. A
successful build on Orion alone does not prove the upgrade ran. Reverting
the builder stops link updates. The existing link continues to protect its
closure until an operator verifies and retires it separately.
