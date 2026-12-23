# Distributed sccache enrollment

**Status:** Workers enrolled. Kepler stages this change for the next boot.

For an already enrolled Kepler, run `just dry kepler` and inspect the change.
With rollout approval, `just switch-kepler` stages the generation. It becomes
active only after a reboot. Use `just reboot-kepler` from a separate control
host during an approved window. The reboot interrupts running services.
Then follow step 6 in a fresh session. Steps 1–5 are for initial enrollment.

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
6. After activation, start a fresh login. Confirm `RUSTC_WRAPPER` names a
   store path ending in `/bin/sccache`, `CARGO_BUILD_JOBS=4` and
   `CARGO_INCREMENTAL=0`. In an approved shell use a disposable Rust
   library with unique source. Run `cargo build --offline` and inspect
   `SCCACHE_SERVER_UDS="$XDG_RUNTIME_DIR/sccache-offload.sock" sccache --show-stats`.
   Require a worker success, then a Rust hit after rebuilding with
   `--target-dir warm` in a fresh directory. A scheduler response alone is
   insufficient. Build again with `RUSTC_WRAPPER= cargo build --offline --target-dir private`
   and check there is no new compiler request from this build.
7. In a disposable shell without `SOURCE_DATE_EPOCH`, `NIX_HARDENING_ENABLE`,
   `NIX_HARDENING_DISABLE` or custom include
   paths, compile unique C and C++ inputs with `"$RUSTC_WRAPPER" cc -c probe.c`
   and `"$RUSTC_WRAPPER" c++ -c probe.cpp`. Inspect the corresponding
   `$XDG_RUNTIME_DIR/sccache-cc-*.sock` using the same stats command.
   Expect worker successes and no new distribution failures. When idle,
   stop that daemon, then compile a changed input through cc-rs and verify
   another remote success with the same archive.
8. For credential rotation or rollback, wait for builds to finish. Run
   `SCCACHE_SERVER_UDS="$sock" sccache --stop-server` for each of the
   above sockets. Clear `RUSTC_WRAPPER` to bypass the pool immediately.
   Removing enrollment from the flake disables the distributed role on
   the next activation. Revoke a compromised worker by rotating the
   signing key and reissuing retained workers' JWTs.
