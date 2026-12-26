# Discovery scheduled upgrade

## PL

At 314f6dd1 the 22:00 Orion warm succeeded on December 25 at 22:27 local.
Midnight GC logged deletion of both the NVIDIA firmware and aggregate firmware
paths. Discovery's 05:14 boot build then failed sending the unsigned aggregate
to the restricted builder. Both paths belong to the running Discovery closure.

Keep one replaceable Discovery output link outside the Git checkout. Orion
had 50 GiB free at inspection. The current Discovery closure is 13.2 GiB before sharing.
Both closures can coexist during replacement.
Moving GC would retain the entire fleet warm longer (recent collections freed
39–71 GiB). Retain remote-only placement, signature enforcement, the existing
cache budget, GC, health checks and reboot window. A newer main after the warm
can still miss. No local fallback or new signing authority.

## IP

desktop-nixos owns all three examples. The component definition is
modules/hosts/discovery/default.nix. Its upgrade-availability.feature scenario
“A successful warm survives the scheduled collection” needs a live overnight
check of the same revision, GC roots, paths and upgrade result after rollout.
The module and implementation at modules/services/nix-cache.nix own
cache-retention.feature “A failed Discovery build preserves the last success”
and cache-output-links.feature “Only Discovery gets a stable output link”.
These are draft Gherkin examples without a step runner. Exercise the evaluated script with isolated
builds in tests/build-process/cache-retention.bats. Run
`bats tests/build-process/cache-retention.bats` for success, failure and
replacement. Expect a missing first link before the fix. Run
`python3 -m pytest -q tests/build-process tests/distributed-builds` and require
zero exit with all cases passed. Verify Orion and Discovery dry builds and
just check-fast. Deploy Orion first after review. For rollback restore the
previous builder and retire only the dedicated link after verifying ownership.

## RV

The first isolated run failed on the missing Discovery link. The revised
builder passed success, failure and replacement with the real Nix store
interface. The test replaces Git and fleet installables. It checks registration
after failure, then confirms that only the old result becomes collectible.
Other hosts keep their link-free builds. CI runs the Bats case separately
from the build budget and builder enrollment tests.

The review identified two recovery pitfalls. A checkout can advance before
a failed build, and matching any firmware name cannot prove that both required
inputs are available. The [operator checks](../../reference/discovery-cache-recovery.md)
now use the successful run's revision and both paths. The 60 focused pytest
cases, pinned development shell checks and both host dry builds passed.
The historical Orion suite compares store paths with db7d86c8. Its kernel
and Wake-on-LAN differences already exist at 314f6dd1. Comparing those
evaluated options against 314f6dd1 changed only the builder script and its
generated start command. Keep the overnight check open until deployed.
