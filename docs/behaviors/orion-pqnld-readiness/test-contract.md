# Orion pqnld readiness contract

**Status:** assertion-failing RED observed; focused, native recovery and Orion configuration gates pass; publication prepared, deployment pending.

1. Home Manager installs Strata as a required dependency of
   `pqnld-decisions.service`; retain its `default.target` startup.
2. Strata's startup completes only when health is a JSON object with
   `status: ok`, `service: strata`, and boolean `loaded: true`. Delay and retry on
   unloaded state, other identities, missing or mistyped fields, malformed JSON,
   HTTP errors, and connection errors. Bound the wait with a ten-minute systemd
   startup timeout and short per-request timeouts.
3. Execute the shipped shell gate with real Bash and jq and synthetic curl
   responses. Verify each failure causes a wait before the subsequent ready
   response succeeds; an already-ready model needs no wait.
4. Run `just lint`, `just fmt-check`, `just docs-check`, and `just dry orion` before
   claiming the host configuration gate passed. The permitted non-sudo
   `nix build .#nixosConfigurations.orion.config.system.build.toplevel --dry-run --no-link`
   is the equivalent host gate observed here. No full local flake check.
5. On a failed initial Strata start, its automatic retry must pull pqnld into a
   new start transaction. An explicit pqnld stop remains effective while Strata
   stays healthy; no continuous enforcement of pqnld activation.

The source tests are not a reboot or activation proof. Post-deployment checks
must verify the actual dependency, loaded model, lettered readout, and a real
typed gateway decision. The existing unmanaged pqnld unit must retain its
`After=strata-flash-next.service` ordering; this slice does not adopt or replace
that unit.
