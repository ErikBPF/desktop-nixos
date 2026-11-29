# OCR collector hardening

**Status:** Regression contract, 2026-11-28.

The [human seed](behavior.md) asks for hardening after an apparent review stall.
The observed worker pickup was healthy; CI deferrals and a serial OCR pass
accounted for the wait. Preserve CI gating, worker scheduling, scoped model
credentials, advisory OCR, and the existing timeout ceilings.

- Charge checkout time against the remaining OCR run budget, using a monotonic
  clock. Recompute the allowance before starting the model. If preparation
  exhausts it, write an error artifact and continue without invoking OCR.
- When a nonzero exit or timeout interrupts a pass that wrote candidates,
  retain those candidates and mark the artifact `partial`.
- Log the head and allowance before the CLI starts; log successful completion.
  These lifecycle records contain no credentials or candidate text.

Bound regressions: `tests/pr-review-ocr/test_ocr.py`. Adjacent coverage:
`tests/pr-review-flow.py` and the existing collector, claim, ledger, publisher,
and metrics suites. This contract does not claim live deployment validation.
