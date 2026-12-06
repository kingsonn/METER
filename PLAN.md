# Build plan — status

Checkpoint: release `1.0`, pack `pk1-5df5cfbcb69a27fc`.

Live bundle `run-08`: 480 specs → 2,730 candidates → **2,502 admitted** (yield 0.916), oracle
agreement 1.0, fault gate 1.0 detected / 1.0 clean, **787 pairs**, 384 scenes,
splits 1,693 in-distribution / 311 field-conditions / 218 layout-shift / 179 annotation-off /
101 axis-shift. Sealed holdout: 267 items.

| # | Step | Status |
|---|------|--------|
| 1 | Fix compile error in `app/tasks/page.tsx`, tsc clean | done — `npx tsc --noEmit` exit 0 |
| 2 | Rebuild 240-spec bundle, verify yield/splits/Tier-A/duplicates | done — numbers above, `run.tier_a` 356 sampled / 341 agree |
| 3 | Cross-check METER-ASSESSMENT.md against code, update doc | done — figures refreshed to the rebuilt bundle, `/diag` route claim corrected |
| 4 | Browser-check `/`, `/tasks`, `/report` at 390 and 1280 px | done — all three routes, filters reset, provenance panel renders |
| 5 | Final production build after header change, restart preview | done — `next build` exit 0, four routes prerendered, preview serves 200 on all three |
| 6 | Report done / verified / external | this file + final message |

## Defects fixed during this run

1. **Pairing label lied in both directions.** 27 abstention bases had no `pair_role` (explorer said
   "unpaired" while the twin shipped) and 23 composite bases kept `pair_role = "base"` after their
   twin was rejected. `worker/cli.py` now sets the role on abstention bases, reconciles every record
   against the surviving pair list, and takes `run.pairs` from that list.
2. **No shipping threshold.** `worker/eval/run.py` now ends with `shipping_gate()`: image accuracy
   ≥ 0.70, text-only baseline ≤ 0.20, recorded as `run.eval.shipping_gate` and exiting 1 when
   blocked. Calibrated on the run-07 numbers (0.774 / 0.028).

## Verification commands

- `npx tsc --noEmit -p tsconfig.json` → exit 0
- `npx next build` → exit 0, routes `/`, `/report`, `/tasks`
- pairing integrity script over `public/data/run.json` → 0 bases without a partner, 0 pairs with a
  missing member, `run.pairs == len(pairs) == 787`
- gate logic on synthetic results → 4/4 cases as designed

## Eval artifacts

- `evals/meter-eval.jsonl` — the eval set, 2,502 cases with `tags = [archetype, capability, split]`,
  expected answer and tolerance, exported from `public/data/run.json` by `scripts/export_eval.py`
  (the packager refuses a case list that does not match the bundle case for case).
- `worker/eval/run.py` — the runner (prompt v4), now ending in `shipping_gate()`; `--sealed` scores
  the 267-item holdout into `run.eval.sealed`, beside the public numbers rather than inside them.
- `evals/results/` — per-tag pass rates, latency and gate outcome, one file per endpoint and run.
  Regression slice is the 267-item private holdout, kept out of the public set.

## External — needs the user

- **Blind human audit (H1).** `public/data/audit/audit-sheet.csv` (30 items) is exported but unjudged;
  it needs a person who does not see `audit-key.json`, then
  `python3 -m worker.cli audit-grade --sheet public/data/audit/audit-sheet.csv`.
- **Sealed arm at full size.** `--sealed` scores the 267-item holdout; on the free Gemini tier
  (250 calls a day) that is two days with `--resume`.
