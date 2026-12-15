# AppRole issuance review dates

**15 December 2026 UTC · desktop-nixos · based on 7c0b4df8**

> close remaing gaps

[The Discovery observer](openbao-audit-contract.md) now retains a review date
when an issuance response supplies a positive lifetime and the matching request
is visible. No issuance, rotation, credential lookup, policy or privilege changes
are required. This is prospective evidence. Older SecretIDs still lack verified
expiry dates.

## Verification and limits

The original observer failed the new aggregate assertion. Disposable request
and response fixtures covered the previous segment, absent requests, missing
or malformed lifetime evidence, failures, immediate review, silent windows and
private data. The evaluated service script preserved a synthetic issuance
report across a subsequent quiet window. Discovery's NixOS dry build passed.
Local and remote service derivations matched. The timer was unchanged.

Only the service executable reference changed during early activation.
After incorporating the malformed-record fix from #639, the 03:30 UTC
root-owned 0600 report counted 1,079 responses, zero errors
and zero successful AppRole issuance responses in its one-hour sample.
The next timer run was scheduled for 04:00 UTC. No live credential was issued
to test the positive path. The report cannot recover missed windows.

## Receipt recovery review

Review of 7746fdf6 found that a quiet hour could overwrite an issuance report
if its archive link failed. The injected link failure reproduced this loss.
The service now retries a pending report before collecting another window.
The evaluated service writer passed link failure, interruption after linking,
quiet-window recovery, private mode and same-window conflict checks. The
combined observer also rejects malformed error fields before classifying
audit activity.
On Discovery at 03:54 UTC, the updated service counted 1,084 responses,
zero errors and zero issuance events. The 0600 report was published with no
pending file left behind. The timer ran at 04:00 UTC with 1,090 responses and
no errors or issuance events.

An impossible February date on a synthetic prior issuance request reproduced
the false quiet-hour result. With the calendar validation from #639, the
combined observer rejected the request without publishing a report.

Review of 7bd608e0 identified an interrupted write that could leave invalid
JSON blocking the next collection. A one-byte write followed by failure
reproduced the issue. The service now stages privately and links the completed
report into place atomically. The short-write fixture left the previous report
intact, no pending file and a successful next collection.

## Early activation rollback

Before the next normal NixOS switch, confirm the loaded service still comes
from the local systemd link and the saved service package matches the
previous installation. As root on Discovery, restore only that service and
its GC root. Preserve the timer, receipts and other units.

```bash
set -eu
unit=openbao-audit-observation.service
root=/nix/var/nix/gcroots/$unit
link=/usr/local/lib/systemd/system/$unit
old=$(readlink "$root.before-issuance")
test -f "$old/$unit"
test "$(systemctl show "$unit" -p FragmentPath --value)" = "$link"
test "$(readlink "$link")" = "$(readlink "$root")/$unit"
ln -sT "$old" "$root.restore"
mv -Tf "$root.restore" "$root"
ln -sT "$old/$unit" "$link.restore"
mv -Tf "$link.restore" "$link"
systemctl daemon-reload
systemctl start "$unit"
systemctl is-active openbao-audit-observation.timer
```

After a normal NixOS deployment, revert the observation change through the
host configuration instead.
