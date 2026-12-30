# Harbor reader checks, 30 December 2026

> lets do harbor fix

At desktop-nixos `e917470c` the three stage 3 warnings indicated the
earliest listed deadline. The December 28 assurance review had verified
the replacement readers. Older records can have other consumers. Preserve
the [expiry check](approle-expiry.md) and follow the [rotation procedure](reader-rotation.md)
before any issuance or retirement.

## Live evidence

The existing Discovery reader recipe, Kepler's K3s client and Challenger's
Podman client could pull the pinned private HA image. Endeavour's normal
Podman pull failed. Its default auth link was missing even though the
managed render worked when selected explicitly. The system tmpfiles
service had run before the user manager. Reapplying only the installed
link rule as the user restored a normal pull. This proves the path was
needed. It does not prove when the link disappeared, or which SecretID
was used for a given registry pull.

## Persistent fix

The [session example](../../../modules/services/harbor-reader.feature)
covers both Podman hosts. Home Manager user tmpfiles resolves `%t` inside
the active session, creates a private directory and links the reader
without replacing an existing auth file. Discovery keeps its home directory
link. Kepler keeps its K3s configuration. No credential or alert rule changes.

The initial source assertion failed on the missing user rule. The final
`test_podman_auth_follows_user_runtime` evaluates both configurations and
runs the emitted rules in an isolated runtime directory. It verifies
link creation and preservation of an existing file. These are direct
checks without a Gherkin runner. All eight host tests and seven HA reader
tests passed. Roll back the module and both host settings together.
After deployment verify the link and an authenticated private pull again
when the user manager next starts.

Local checks passed for lint, formatting, documentation and dry builds of
Endeavour, Challenger, Discovery and Kepler. Evaluation showed only the
two Podman users receive session rules. Discovery retains the system rule
and Kepler has neither link. No live logout or reboot was performed.

## Review on 30 December

> adapt monitoring. Lets then do a /rv and create prs

Review of `770feda9` confirmed user tmpfiles setup on both laptops and
no added session rules on the Docker or K3s hosts. Both laptops have
lingering user managers. Logout alone may leave the manager running.
Verify after a real manager restart or reboot during normal maintenance.
For an already running session missing the link after rollout, run
`systemd-tmpfiles --user --create --prefix="$XDG_RUNTIME_DIR/containers/auth.json"`
as the runtime user and repeat the private pull. Preserve existing files.
