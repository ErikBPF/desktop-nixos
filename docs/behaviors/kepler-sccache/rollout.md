# Distributed sccache enrollment

**Status:** Workers enrolled. Kepler client activation awaits maintenance boot.

1. Review the companion change to `homelab-iac/tailscale/acl/policy.hujson`.
   Its operator applies the policy. Kepler must reach Orion on TCP 10600
   and both workers on TCP 10501. Apollo registers with Orion on TCP
   10600 and Orion assigns work to Apollo on TCP 10501. Scheduler HTTP
   relies on Tailscale encryption. Keep these ports off the LAN.
2. Use the [upstream authentication helpers](https://github.com/mozilla/sccache/blob/v0.19.0/docs/Distributed.md)
   from the pinned `pkgs.sccache.override { distributed = true; }`. Capture
   `sccache-dist auth generate-shared-token` for Kepler and
   `sccache-dist auth generate-jwt-hs256-key` for Orion directly into
   protected storage. Use a private memory-backed directory with mode 0700,
   umask 077 and shell tracing disabled. Never put values in arguments,
   shell history, logs or the checkout.
3. Render a private scheduler TOML using the [module](../../../modules/services/sccache-dist.nix)
   format. Generate separate worker JWTs with
   `sccache-dist auth generate-jwt-hs256-server-token --config "$config" --server "$address"`.
   Each address is that worker's `fleet.json` Tailscale IPv4 followed by
   `:10501`. Capture stdout directly. Regenerate tokens on address changes.
4. Encrypt each host's mapping with explicit verified host-specific age
   recipients using `sops encrypt --age "$recipient" --input-type yaml --output-type yaml /dev/stdin`.
   Run from a private directory outside the checkout because the default
   creation rule covers another file. Verify host decryption
   and encrypted metadata without logging values. Only encrypted files go
   under `secrets/sops/`. Destroy temporary plaintext after verification.

| File | Top-level keys |
| --- | --- |
| `sccache-orion.yaml` | `sccache-client-token`, `sccache-signing-key`, `sccache-worker-jwt` |
| `sccache-kepler.yaml` | `sccache-client-token` |
| `sccache-apollo.yaml` | `sccache-worker-jwt` |

5. Track the encrypted files for flake evaluation. Run `just dry orion`,
   `just dry kepler` and `just dry apollo` again with enrollment enabled.
   Use the approved fleet rollout path, starting with Orion, then Kepler,
   then Apollo. Preserve Kepler's operator-controlled activation hold.
   Check `sccache-scheduler.service` on Orion and `sccache-worker.service`
   on each enrolled worker.
6. In a fresh login use a disposable Rust library with unique source.
   Run `cargo offload build`, then inspect the isolated daemon with
   `SCCACHE_SERVER_UDS="$XDG_RUNTIME_DIR/sccache-offload.sock" sccache --show-stats`.
   Require a distributed compile attributed to the worker. A positive
   `--dist-status` alone proves neither authentication nor placement.
   Repeat with a new empty target directory and check for a Rust cache hit.
   Verify both workers with independent cold inputs. Confirm that ordinary
   Cargo still works with the pool unavailable.
7. On client credential rotation or rollback, run
   `SCCACHE_SERVER_UDS="$XDG_RUNTIME_DIR/sccache-offload.sock" sccache --stop-server`
   between builds. Removing a host's encrypted file from the flake disables
   its distributed role on the next activation. Revoke a compromised worker
   by rotating the signing key and reissuing retained workers' JWTs.
