# Discovery OpenBao audit observation

**15 December 2026 UTC · desktop-nixos · b8e01f4e**

> lets only do scanning and monitoring for now. No actual behavior change
>
> close remaing gaps

## Result

The [hourly observer](openbao-audit-contract.md) processes two private audit segments on Discovery and stores only the last successful hourly counts and window end. The existing offline observer still accepts sanitized evidence. The operator approved recurring monitoring. The OpenBao service, policies, logging configuration and access grants stayed unchanged.

## Evidence and review

- RED — Fixtures caught the missing command, a false rejection of empty regular files and an absent timestamp. Numeric mode and inode checks now reject symlinks and concurrent rotation. A quiet window yields null classifications.
- GREEN — Disposable tests cover denials, unrelated errors, policy updates, non-policy requests, unknown telemetry, malformed data and file safety. The original offline audit test passed. The two NixOS units built and the Discovery toplevel dry run succeeded.
- Delivery — Discovery refused unsigned build outputs. Copying only the Nix module and shell source and rebuilding through Discovery produced both expected store paths. No trust settings changed. The approved early activation linked those units into the local systemd search path and created two persistent GC roots. No system switch occurred.
- Live — The 03:11:57 UTC window contained 1,026 responses, zero top-level errors, zero denials and zero successful named policy writes. The root-owned report was mode 0600. Systemd reported successful execution with networking disabled. The timer was active and wanted by timers.target with the next run scheduled for 04:00 UTC. OpenBao remained active.

## Limits and recovery

Neither a reboot nor the next hourly run was observed. A quiet window cannot establish delivery health. Compressed history and independent delivery signals remain outside this sample. Stop only this timer to pause. Follow the documented link checks and cleanup after switching to declarative ownership.

## Review follow-up

[PR 639 review](https://github.com/ErikBPF/desktop-nixos/pull/639#issuecomment-7722278696)
identified a false quiet hour. A timestamp-only prior record and empty current
file reproduced the issue after rebasing onto ec99a59b. The classifier now checks
event type and request metadata before accepting any timestamp as evidence of
coverage. Tests reject both malformed request and response boundaries and retain
the valid quiet-window case. A read-only sample on Discovery at 03:28 UTC
counted 1,083 responses with no errors. It did not replace the installed units.

The [follow-up review of 073b8211](https://github.com/ErikBPF/desktop-nixos/pull/639#issuecomment-7722278696)
found that jq treated an explicit false error as absent. A policy write with
that value reproduced the false success. The observer now rejects any present
non-string error before filtering by time. Tests cover both the prior record
and a current response with booleans, null, a number, an array and an object.
An omitted error or empty string still allows a successful policy response.
These are fixture results. The base observer was not redeployed separately.

[Review of d9a42b61](https://github.com/ErikBPF/desktop-nixos/pull/639#issuecomment-7722278696)
found that jq normalizes 31 February. An impossible prior date followed by an
empty active segment reproduced a false quiet hour. A separate regression
reproduced the same problem with blank operation or path metadata. The observer
now requires a canonical UTC second after stripping optional fractional seconds
(up to nine digits), a valid calendar round trip and nonblank request fields.
Fixtures reject malformed timestamps and accept real leap days with and without
fractions. No separate service update was performed.
