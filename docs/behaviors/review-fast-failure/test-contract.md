# Native review timeout configuration

**Status:** Assertion RED then GREEN observed; configuration gates passed.

## Delivered boundary

Only Daedalus gets the explicit 90-second timeout for
`opencode-go/codex-gpt-6.2-astra`, three outer attempts per retry block, and zero
inner streaming retries. The follow-up reduces the default claim TTL from 1800
to 900 seconds. Existing leases keep their recorded expiry; explicit
`--claim-ttl` overrides remain supported. Argus, host OCR, and queue attempt
accounting retain their current behavior. No agent runtime source patch,
plugin, retry proxy, or dependency is introduced.

Run from this checkout:

```sh
nix eval --json .#nixosConfigurations.discovery.config.services.hermes-agent-oci-daedalus --apply 's: assert (s.settings.providers."opencode-go".models."codex-gpt-6.2-astra".timeout_seconds or 1800) == 90; assert (s.extraEnvironment.HERMES_STREAM_RETRIES or "2") == "0"; assert (s.settings.agent.api_max_retries or 3) == 3; { timeout = s.settings.providers."opencode-go".models."codex-gpt-6.2-astra".timeout_seconds; streamRetries = s.extraEnvironment.HERMES_STREAM_RETRIES; attempts = s.settings.agent.api_max_retries; }'
```

At base `2a14a15e`, this exited 1 with the assertion failure
`an integer with value '1800' is not equal to an integer with value '90'`.
Here 1800 is the assertion's explicit fallback: the model timeout was absent.
The runtime has separate defaults for streaming read gaps and request/write
timeouts. This checks effective Nix service configuration, not live HTTP behavior.

Required final gates: `just lint`, `just fmt-check`, `just docs-check`,
`python3 tests/pr-review-flow.py`, `python3 tests/pr-review-publish.py`, and
`nix build .#nixosConfigurations.discovery.config.system.build.toplevel --dry-run`.
Inspect the rendered Daedalus environment and ensure Argus does not inherit the
stream retry override or the model timeout.

All listed gates passed. The assertion returned
`{"attempts":3,"streamRetries":"0","timeout":90}`; rendered Daedalus environment
contained the stream override, while both corresponding Argus settings were
absent. The flow suite passed 22 checks. Discovery dry-run evaluated the system
successfully; it did not build or switch it.

## Runtime follow-up acceptance

Before guarded five-minute leases: pass exact execution identity into claim script
environment; fence ownership updates; protect active owners in collector pruning
and queue claims; recover failed/unknown executions without resetting attempts;
preserve packets awaiting publication. Test concurrent claimers, stale callbacks,
PID reuse, DB/schema failure, legacy owners, crash recovery, and exhausted attempts.

Before claiming strict HTTP bounds: retain one monotonic deadline and attempt
counter across stream retries, recovery, and fallback; clamp waits to remaining
budget. Test permanent 4xx, repeated 5xx, transport failures, Retry-After 600,
context repair, and a stream producing a token every 89 seconds. The last case
distinguishes a hard deadline from a read-gap timeout. Fresh logical requests
after successful tool calls receive a fresh budget. These scenarios are pending;
no `.feature` scenario or live outage test is claimed.
