# Orion pqnld backend readiness

**Status:** accepted narrow correction; source correction prepared; deployment pending.

Human seed, verbatim:

> add a depends on on strate. Is ha ready to be used with satelites?

The standing pqnld unit already orders itself after and wants Strata. It must
also require Strata and wait until the served model is loaded before its startup
readout probe can run. Preserve the serving command, model profile, GPU access,
parallelism, logprob calibration, and existing stop timeout.

Satellite readiness is a separate live HA verification owned by the parent
session; this host dependency alone does not prove that journey.
