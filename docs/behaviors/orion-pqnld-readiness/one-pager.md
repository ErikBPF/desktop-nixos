# Orion pqnld waits for loaded Strata

**Stage / revision:** publication preparation / 3
**Status:** source, native recovery and Orion configuration gates pass; PR prepared, deployment pending

## Outcome and scope

The requested dependency is declared in Orion's existing Strata service. The
verbatim human seed is retained in [behavior.md](behavior.md): “add a depends on
on strate. Is ha ready to be used with satelites?” HA and satellite readiness remain a separate live verification.

The observed pqnld process started before the backend became ready, selected
and cached echo readout, and subsequently called a Strata endpoint that returns
404. The standing pqnld unit already has `After` and `Wants` for Strata, so plain
process ordering was insufficient. Its existing `After` now waits for Strata's
post-start readiness check to complete rather than merely for Podman to launch.

## Changes and decisions

`ExecStartPost` polls the official health endpoint until the response is a JSON
object with `status: ok`, `service: strata`, and boolean `loaded: true`. The
predicate matches the existing fleet health probe. Curl connections and requests
are bounded; a ten-minute systemd startup timeout bounds the overall wait. The
serving command, profile, image, devices, parallelism, logprob calibration and
stop timeout are unchanged.

`Install.RequiredBy` creates the dependency from `pqnld-decisions.service` to
Strata, while `default.target` startup remains. Pinned Home Manager generates the `.requires` symlink. Strata also wants
pqnld on each start: otherwise a failed initial backend start cancels pqnld's
job and a later automatic backend restart leaves it inactive. This start-time
relationship permits an operator to stop pqnld while Strata remains healthy;
it does not continuously force it back on.

## Evidence and limits

The original focused RED run produced eleven assertion failures: the required
dependency and readiness gate were absent. After implementation, the complete
Orion Flash Next suite passes **24 tests**. Ten cases execute the shipped shell
gate with real Bash and jq against synthetic curl responses, checking immediate
success or one required wait for unloaded, wrong, malformed or failed responses.
ShellCheck passes the extracted readiness script.

A separate disposable local user-systemd fixture reproduced the boot recovery
failure without reverse `Wants`, then passed after adding it. It verifies initial
startup blocks, backend automatic recovery starts the dependent, and explicitly
stopping the dependent remains effective. Fixture units were removed afterward;
no production unit or service was changed. [RED evidence](evidence/red.md)
records the baseline and commands. One intermediate run exposed an omitted Nix
fleet-address substitution in the Python test harness; correcting that harness,
without changing production code, produced the final focused result.

Independent parent review checked the dependency direction, startup failure
recovery, readiness predicate and preserved serving settings. Final owner lint,
formatting and documentation checks pass. A separate parent run of all **24
tests** passes. The permitted non-sudo host gate, `nix build
.#nixosConfigurations.orion.config.system.build.toplevel --dry-run --no-link`,
exits zero; its receipt is `strata-final-dry.log` in the diagnostic directory.
It plans 427 derivations and carries existing upstream version/deprecation
warnings. This validates configuration evaluation, not closure realization or
activation. No commit, publication, deployment, reboot or standing-service
change is included in this stage.

Earlier parent probes found the live HA route failing and both registered
satellite entities unavailable. Those observations precede this publication
preparation and are not deployment evidence for this independent Orion slice.

## Delivery and recovery

The [activation and rollback prerequisites](activation.md) preserve the existing
unmanaged pqnld unit and its `After=strata-flash-next.service` ordering. This
slice declares Strata readiness and its dependency links; it does not adopt that
unit or deploy the complete host configuration. Review the effective Orion
activation diff and any unmanaged Strata `.backup` collision before switching.

Use `just switch-orion`, then `just restart-orion-flash-next`: Home Manager
deliberately leaves user-service activation to the operator. Require the actual
dependency, loaded model, lettered readout and a real typed gateway decision
afterward. A reviewed source reversal, the same owner checks and activation
entry points restore this module's baseline; keep the retired competing
`ai-models` stack stopped. No model or session data is removed. Raw receipts remain under
`/tmp/ha-readiness-20261128-89q308_w/` and may disappear with temporary storage.
