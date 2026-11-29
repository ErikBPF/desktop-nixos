# Review failure latency

**Status:** Human seed preserved; native configuration mitigation in review.

## Human seed (verbatim)

> check average sucessful review time. 30 min seems to be overkill. Lets also try to find a way to fail fast if some requisition hits 4** or 5** codes after a few retries on execution

> do a /rv and create pr

The proposed five-minute lease, three total attempts, and 120-second shared
deadline were reviewed against the installed official Hermes image before
implementation. They remain desired behavior; this PR delivers only the native
configuration mitigation supported by that runtime. See the
[RV report](rv-report.md) for the verified gaps and remaining work.

Successful worker duration excludes advisory OCR before claim and idle cron
ticks. Publication latency is a separate measure. Preserve native handling of
permanent client errors and context repair; optional tool-resource 404s must not
become review failures.
