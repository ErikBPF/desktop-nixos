# Kepler compiler checks

**Status:** Default distribution supersedes the initial opt-in behavior.

- [Cargo defaults](../../../modules/services/cargo-distribution.feature)
  map to `test_dist.py` for evaluated host settings and `offload.bats` for
  credential failure, explicit preflight, metadata and generated inputs.
  Exercise local-only mode with the disposable Cargo check in the rollout.
- [Native compiler packaging](../../../modules/services/nix-compiler-archive.feature)
  maps to the cc and c++ Bats fixture and the live restart check in the
  [rollout](rollout.md). A mocked launcher does not prove placement.

## Original opt-in contract

Kepler reuses Orion's existing WebDAV cache across Rust projects. Only an
explicit Cargo subcommand may send compiler inputs to workers. It must refuse
missing credentials or zero workers and must discard inherited shell secrets.
Keep Nix placement and cache writer permissions unchanged. Only provisioned
hosts may open distributed ports. Verify rendered TOML, scheduler authentication,
worker limits and dry builds for all three hosts. Require a real remote compile
and a second clean-target cache hit before claiming runtime success.

## Observed local verification

- `python3 -m unittest discover -s tests/sccache-security` passed five
  tests including three synthetic NixOS configurations with fake SOPS file
  paths. These exercise rendered TOML without decrypting or booting a host.
- `bats tests/sccache-security/offload.bats` passed both launcher tests.
  ShellCheck passed. The existing nginx HTTP verifier passed 38 checks.
- Two separate offline Cargo 1.98.1 library projects referenced a common
  path dependency. Each had its own target directory, incremental compilation
  disabled, and a fresh sccache daemon. The first saw two misses. The second
  saw one hit and one miss. Neither reported a cache write error. The nginx
  server ran on loopback using the actual module's rendered location rules.
- The installed sccache packaged the Nix Rust 1.98.1 toolchain into a 403 MiB
  archive containing the real compiler. An isolated scheduler status fixture
  returned two workers to the pinned client. These observations do not
  demonstrate remote execution or speedup.
- Three focused Nix builder regressions passed. `just lint`, `just fmt-check`
  and `just docs-check` passed. The ACL companion's local TCP/UDP matrix and
  16 Bats tests passed. No provider apply was run.
- `just dry` exited successfully for Kepler, Orion, Apollo, Endeavour and
  Challenger without enrollment files. Orion cache lookups timed out during
  its reboot. The service became reachable again. Dry builds do not realize
  the distributed package or exercise the worker sandbox.
