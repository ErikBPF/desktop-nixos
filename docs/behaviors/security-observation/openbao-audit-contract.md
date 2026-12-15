# Discovery OpenBao audit counters

Run `python3 -B tests/openbao-audit-observation.py` with Bash and jq for disposable rotation, privacy and classification checks. The test replaces sudo and the log paths. It never contacts Discovery.

For a one-off operator check with existing Discovery access, run from a trusted desktop-nixos checkout.

```sh
IP=$(just _host-ip discovery)
ssh -p 2222 -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 \
  erik@"$IP" 'bash -s' < scripts/openbao-audit-observation.sh
```

Discovery reads the current and previous uncompressed mode-0600 audit segments with sudo. Local jq returns only counts for the preceding hour, ending at the last whole UTC second. Do not enable tracing or save the input. A denied response has a top-level error containing `permission denied`. The errors count includes these denials. Policy changes count successful create, update and delete responses on named policy endpoints. These observations establish neither effective configuration changes nor end-to-end delivery.

No responses means null classifications. A missing prior timestamp, unreadable or malformed input, or rotation during the sample fails without a report. Check rotation and retry. Do not infer a delivery gap from a quiet hour or sum overlapping reports. The one-off command does not require an OpenBao credential.

## Activate only the Discovery observer before the next host switch

The declarative timer runs hourly. It atomically replaces the private report at
`/var/lib/openbao-audit-observation/latest.json` only on success. Check
`window_end_seconds` for freshness. The service runs locally without networking
or a standing credential. A missed run cannot recover a previous window.

For approved early activation, use the evaluated unit closures from this checkout.
The following Bash procedure requires vacant unit names. It links immutable units
under the persistent local systemd path with GC roots. NixOS units under
`/etc/systemd/system` take precedence after the normal Discovery deployment.

```bash
set -euo pipefail
ip=$(just _host-ip discovery)
target=(ssh -n -p 2222 -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 "erik@$ip")
name=openbao-audit-observation
units=()
for type in service timer; do
  unit="$name.$type"
  test "$("${target[@]}" systemctl show "$unit" -p LoadState --value)" = not-found
  path=$(nix build --no-link --print-out-paths --no-write-lock-file \
    ".#nixosConfigurations.discovery.config.systemd.units.\"$unit\".unit")
  test -f "$path/$unit"
  units+=("$path")
done
module=$(nix store add-path modules/hosts/discovery/_audit-observation.nix)
observer=$(nix store add-path scripts/openbao-audit-observation.sh)
nix copy --to "ssh-ng://erik@$ip:2222" "$module" "$observer"
expression="let host = import <nixpkgs/nixos> { configuration = { imports = [(import $module (builtins.storePath \"$observer\"))]; system.stateVersion = \"26.11\"; }; }; in map (type: host.config.systemd.units.\${\"openbao-audit-observation.\" + type}.unit) [\"service\" \"timer\"]"
built=$("${target[@]}" "nix-build --no-out-link -E '$expression'")
test "$built" = "$(printf '%s\n' "${units[@]}")"
base=/usr/local/lib/systemd/system
"${target[@]}" sudo -n mkdir -p "$base/timers.target.wants"
for path in "${units[@]}"; do
  unit=${path##*-unit-}
  "${target[@]}" sudo -n ln -sT "$path" "/nix/var/nix/gcroots/$unit"
  "${target[@]}" sudo -n ln -sT "$path/$unit" "$base/$unit"
done
"${target[@]}" sudo -n ln -sT "../$name.timer" "$base/timers.target.wants/$name.timer"
"${target[@]}" sudo -n systemctl daemon-reload
"${target[@]}" sudo -n systemctl start "$name.service"
"${target[@]}" sudo -n systemctl start "$name.timer"
"${target[@]}" systemctl show "$name.service" -p Result -p ExecMainStatus
"${target[@]}" systemctl show "$name.timer" -p ActiveState -p NextElapseUSecRealtime
"${target[@]}" sudo -n stat -c '%a:%U' /var/lib/openbao-audit-observation/latest.json
"${target[@]}" sudo -n cat /var/lib/openbao-audit-observation/latest.json
```

To pause, run `sudo systemctl stop openbao-audit-observation.timer` on
Discovery. Existing reports remain private. To retire the local links after a
normal switch, first verify both FragmentPath values point to the NixOS units
and the timer is wanted by timers.target under /etc. For rollback before a
switch, stop the timer first. In either case, verify the targets of the five
links match the reviewed installation, then unlink only this timer from
`$base/timers.target.wants`, this service and timer from `$base`, and their two
GC roots. Run `sudo systemctl daemon-reload` and verify the intended timer
state. To disable a deployed NixOS timer, revert its source and deploy normally.

During early activation, verify `systemctl list-dependencies timers.target --plain`
contains `openbao-audit-observation.timer`. The local vendor dependency loads
the timer even when `systemctl is-enabled` reports disabled. Verify the timer
is active, check the next run, and compare the report mtime and
`window_end_seconds` against the last successful service run. A delayed timer
can produce overlapping windows or skip seconds between consecutive reports.
The observer reads only two segments under the existing 25 MiB rotation policy
and has a two-minute service timeout. Rotation checks do not impose a hard
file-size cap. A missing hour boundary yields no replacement report.
