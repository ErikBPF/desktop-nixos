# Review failure latency: configuration mitigation

**Status:** RV complete for the configuration mitigation; runtime follow-up unmet.

## Outcome and why

The official Daedalus runtime supports a smaller HTTP timeout and disabling
nested streaming retries. This PR configures a 90-second timeout for its review
model, pins three outer attempts per retry block, and sets
`HERMES_STREAM_RETRIES=0`. A broken stream previously received up to three inner
wire attempts before the outer retry loop. The change removes that multiplier.
The timeout bounds HTTP phases and read gaps; it is not a wall-clock deadline.

## Measurements

The retained seven-hour window ended at 2026-11-29 01:10:24 UTC. Read-only
execution records, model-call log metadata, claim output, and publisher journal
events produced the following historical sample:

| Successful work | Count | Mean | Median | p95 | Maximum |
|---|---:|---:|---:|---:|---:|
| Model-backed worker executions | 91 | 37.92s | 36.11s | 54.45s | 98.78s |
| Publication-confirmed subset | 29 | 34.21s | 33.60s | 43.80s | 54.45s |
| Advisory OCR before claim | 52 | 37.58s | 31.47s | 82.33s | 122.51s |

The sample excludes 212 idle outputs and failed worker executions; OCR excludes
four failed/partial passes. The confirmed subset requires a same-bundle
publication after completion and before its next run. Retention limits coverage.
Successful durations alone cannot establish a safe lease or a failure deadline.
These are historical observations, not post-change performance results.

## Verified review findings and decisions

Two independent reviewers traced the pinned official image
`d7800dcb7fe821ba5fb7ec594724a07d3fa972ee2e37092cc9fb8265185c7868`.
The HTTP pass found the extra streaming retry layer in
`agent/chat_completion_helpers.py:5112`. It also rejected the proposed hard
deadline through hooks: raising before dispatch cannot reliably veto requests;
those paths fail open.
Outer transport recovery and fallback can reset attempt counters. Retry-After
can sleep for up to 600 seconds. Native context/error classification remains
authoritative, so this change does not intercept arbitrary tool HTTP errors.

The lease pass found that `claim.py`'s owner PID belongs to the short-lived claim
script. Native cron runs that script before session context and passes no exact
execution ID. Guessing the latest execution row is unsafe with five concurrent
workers. Protecting only claims would also leave collector pruning free to
delete a live review's expired bundle. The 1800-second TTL therefore stays.

## Continuing work and recovery

Strict three-total-attempt and 120-second retry bounds require a Hermes runtime
change and a published, pinned artifact. Reliable five-minute leases additionally
need exact pre-script execution binding, fenced cleanup, and common owner checks
across collector and queue consumers. The [test contract](test-contract.md)
records those unimplemented acceptance cases; they are not satisfied by config.

The host repository owns this configuration; changing the Nix Hermes package
cannot patch the official OCI image. No monkeypatch or custom image is added.
Rollback removes the three settings and redeploys through the owner recipe.
No deployment is included. The explicit streaming timeouts are read/write 90s
and connect/pool 60s. Previously connect/pool defaulted to 30s, write to 1800s,
and read to 120s with possible dynamic extensions. Thus connect/pool waits can
increase. A healthy reasoning pause exceeding 90s can consume an attempt sooner.
Slow trickling streams and Retry-After can still hold the worker; terminal
failures can still retain leases until expiry.

## Evidence and limits

The effective-config assertion failed before the edit: the absent timeout used
the test's explicit 1800 fallback versus expected 90. GREEN returned timeout 90,
outer attempts 3, and stream retries 0. Rendered container environment confirmed
the override; Argus inherited neither setting. Lint, formatting, doc links,
22 review-flow checks, and Discovery toplevel dry-run passed. The latter emits
the existing Home Manager/Nixpkgs version warning. No system build was performed.

The frozen first draft received independent HTTP correctness/security and lease
conformance/adversarial/editorial/simplicity passes. No blocking code findings
remained. Two verified documentation findings were fixed: distinguish assertion
fallback from runtime timeout defaults, and disclose connect/pool 30-to-60s.
Hook veto wording was narrowed to the pre-dispatch path. The optional-tool 404
regression concern does not apply because no HTTP interceptor is introduced.
No production-code rewrite was needed after those passes. Canonical Graphify
AST update completed; no graph topology changes were detected.

Runtime findings are source inspection. No live provider fault injection,
post-deploy behavior, hard-deadline regression, or full-flake CI result is claimed.
Original deadline and lease acceptance remain pending in the test contract.
