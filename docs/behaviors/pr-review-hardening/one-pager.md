# OCR collector hardening

**Status:** Locally validated and independently reviewed; not deployed,
2026-11-28.

## Outcome and why

The OCR wrapper now charges checkout time against a monotonic run deadline,
declines model work when preparation exhausts its allowance, labels retained
interrupted candidates `partial`, and logs the head and allowance before the
CLI blocks. Successful runs also record completion. OCR remains advisory and
its failure still leaves a reviewable bundle.

The [human seed](behavior.md) followed an apparent Hackerman stall. Inspection
showed a healthy 122-second OCR pass with zero LLM failures and subsequent
worker pickup; PR 594 instead waited on a failing `contracts` check. The
hardening addresses concrete wrapper defects without changing that CI policy.

## Changes and decisions

The [test contract](test-contract.md) preserves CI gates, scheduler ownership,
model selection, scoped credentials, and timeout ceilings. Three regressions
cover delayed/exhausted preparation, both nonzero-exit and timeout candidate
retention, and lifecycle logging. No dependencies or new configuration were
needed; the deadline remains internal to one collector process.

## Evidence and limits

Checkout: `worktrees/pr-review-hardening-20261128`, branch
`fix/pr-review-hardening-20261128`, based on `6453e028`.

- Baseline: `pytest -q tests/pr-review-ocr` — 7 passed.
- RED, same command: 5 assertion failures and 9 passes. Slow preparation left
  the old 520-second allowance instead of at most 220; exhausted preparation
  still invoked OCR; both nonzero-exit and timeout artifacts kept `complete`;
  the CLI began before any start record existed.
- GREEN, same command: 10 passed and 4 subtests passed. The collector uses a
  monotonic run deadline, recomputes its allowance after checkout, declines
  an exhausted pass, labels retained candidates partial, and logs start/done.
  First-draft tracked diff receipt: `/tmp/pr-review-hardening-draft1.diff`
  (local, uncommitted). The final rewrite sorted test imports and updated the
  operational reference; it did not change accepted behavior.
- Adjacent validation: `python3 tests/pr-review-flow.py` — 22 checks passed;
  `python3 tests/pr-review-publish.py` — passed.
- Repository gates: `just lint`, `just fmt-check`, `just docs-check`, targeted
  Ruff syntax/import checks, and Discovery toplevel `nix build --dry-run`
  passed. Evaluation emitted the existing Home Manager 26.11 / Nixpkgs 27.05
  version warning. Dry-run validates evaluation and dependency planning,
  not a completed system build or a running service.
- Two fresh independent reviews found no blocking findings: conformance,
  correctness/adversarial, reliability, tests and simplicity; security,
  compatibility, operations, architecture/performance and editorial passes.

These are deterministic local regressions, not failures of live infrastructure.
No production configuration, credentials, review queue, or publication was
changed. The live observations describe the pre-change system only.

## Risks, continuing work and recovery

The existing worktree-removal subprocess still has no timeout. This slice
tightens the model allowance; it does not establish a strict deadline for
every collector operation. The existing systemd unit timeout remains the
outer bound. Neither reviewer found a new security or compatibility issue.

The user authorized PR publication after local validation. Deployment remains
pending; no live model-backed execution of the changed wrapper was attempted.
Reverting the collector patch restores the previous behavior without a data
migration; documents and regressions retain the discovery and RED evidence.
