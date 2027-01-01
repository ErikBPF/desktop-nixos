# Argus incident decisions

## Outcome and owner

Discovery owns the Discord adapter and privileged runner. The original request
is preserved in [behavior.md](behavior.md). The reviewed scope retains automatic
status checks, requires Erik to approve every restart, and sends a private
notification that opens the corresponding Discord message. No approval is
possible from the notification itself.

## Evidence

The baseline at 7e2a055e allowed a direct tool request for a restart. The
old runner socket was root-only while the pinned Hermes image switches to
UID 10000. Its authenticated adapter and the runner now have separate roles.
The container receives a read-only directory bind. The runner checks the
peer UID and requires the PID namespace of the running Argus container.
The adapter binds the guild, parent incident channel, thread, message and
Discord user. Only the adapter receives the transient ticket. The model
can request a proposal but cannot submit a decision.

The original tool test failed because the model could reach the restart
path. Additional failing cases covered the old runner protocol, missing
publisher seed mode, and an unrelated container mentioning Prowlarr. The
[tests](test-contract.md) now include a pinned network-disabled Hermes
fixture. It exercises native plugin discovery, thread context propagation,
owner callbacks, the timer, a simulated recovery and failed ntfy delivery.
Discord interactions, the host boundary and external services are simulated.
The separate runner suite exercises a temporary Unix socket, policy reads,
single-use tickets, health revalidation, rate limits and audit records.
No real restart proves the runtime integration yet.

## Delivery and recovery

[GitOps #340](https://github.com/ErikBPF/homelab-gitops/pull/340) stages
the private publisher and subscriber ACLs outside the live render.
[SWAG #426](https://github.com/ErikBPF/servarr/pull/426) restricts publication
to the gateway and validated Discord link. Discovery must remain on its
current pin until the activation hold is lifted. The next operator must
follow the [handoff](behavior.md#january-1-handoff) in order. Never stage
a phone test by restarting a healthy container. A separate maintenance
window is needed to observe an actual owner click, notification and recovery.

If the publisher is unavailable, Discord remains the decision surface.
Expired, recovered and already consumed proposals cannot authorize a restart.
If a result is lost, inspect the local audit and current health. Do not retry
based on a message timeout. Stop the runner before rolling back an approval
boundary. Preserve its state and keep unrelated checks and jobs unchanged.
