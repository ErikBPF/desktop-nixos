# Kepler client identity

The [request](behavior.md) follows 43 RSA rejections followed by successful
Ed25519 logins. The client module owns modules/hosts/kepler/orion-key.feature beside
modules/hosts/kepler/ssh.nix. Run pytest -q tests/ssh-config for evaluated client options.
The draft example is separate from the pytest checks.

At 314f6dd1 the evaluated configuration failed the IdentitiesOnly assertion.
The new configuration passed for all three targets. A live connection using
the generated config logged Ed25519 acceptance with no rejection on the
same connection. The work GitHub alias and builder are outside the match.
The pinned check-fast gate and dry build passed.

Revert the SSH stanza and reapply the user configuration to restore default
key discovery. No daemon, authorized key or reboot is required.

Independent review identified a potential rewrite on other hosts. Keeping the
override in the existing Kepler home module leaves the shared module unchanged.
The final focused suite passed 18 tests, including an explicit service account
control. On Kepler the evaluated client file was installed atomically at mode
0400 after confirming that only the scoped stanza was added. A plain SSH
connection selected Ed25519 with no failed key on that connection. The managed
source still needs the new revision for future activations.
