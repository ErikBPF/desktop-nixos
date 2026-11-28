# Orion pqnld readiness RED evidence

**Status:** observed assertion failures; final focused suite passes.

Baseline: worktree `fix/orion-pqnld-strata-readiness-20261128`, based on
`6453e028`. Human seed is preserved in [the behavior record](../behavior.md).

Before the production edit:

```text
uv run --no-project --with pytest==9.1.1 python -m pytest -q tests/orion-flash-next/test_startup_readiness.py
11 failed
AssertionError: RequiredBy = ["pqnld-decisions.service"] absent
AssertionError: Strata must gate successful startup on model readiness
```

After adding `RequiredBy` and readiness, a disposable local user-systemd fixture
without reverse backend `Wants` reproduced failed recovery:

```text
python3 /tmp/ha-readiness-20261128-89q308_w/strata-dependency-systemd-smoke.py
AssertionError: pqnld fixture did not recover after Strata became ready
```

The source contract for reverse `Wants` separately failed before that production
edit. Adding the relationship then produced:

```text
STRATA_PQNLD_SYSTEMD_RECOVERY_OK
uv run --no-project --with pytest==9.1.1 python -m pytest -q tests/orion-flash-next
24 passed in 0.34s
```

The native fixture mirrors the declared dependency graph in uniquely named,
disposable local user units. It does not activate the Orion configuration. Its
source and raw logs are retained in the temporary receipt directory alongside
`strata-dependency-red.log`, `strata-dependency-reverse-wants-red.log`,
`strata-dependency-recovery-red.log`, `strata-dependency-recovery-green.log`,
`strata-dependency-green.log`, and the intermediate test-harness repair log.
