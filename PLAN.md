# Build plan — status

Checkpoint: 770f5d1c47e2 (all work uncommitted on top of it).

Live bundle `run-08`: 240 specs → 2,299 candidates → **1,973 admitted** (yield 0.858), oracle
agreement 1.0, fault gate 1.0 detected / 1.0 clean, **853 pairs**, splits
1,894 in-distribution / 41 field-conditions / 32 layout-shift / 6 axis-shift.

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
  missing member, `run.pairs == len(pairs) == 853`
- gate logic on synthetic results → 4/4 cases as designed

## Eval artifacts

- `evals/meter-eval.jsonl` — the eval set, 1,973 cases with `tags = [archetype, capability, split]`,
  expected answer and tolerance, generated from `public/data/run.json`.
- `worker/eval/run.py` — the runner (prompt v3), now ending in `shipping_gate()`.
- `evals/results/gemma-run07-v3.json` — per-tag pass rates, latency and gate outcome from the 426
  cached calls. Regression slice is the 288-item private holdout, kept out of the public set.

## External — needs the user

- **Model eval on run-08.** `worker/.cache/eval` holds 426 cached answers for the *7000-series*
  bundle (prompt v3): image 164/212 = 77.4%, text-only 6/214 = 2.8%. The live bundle is 8000-series
  and uncached, so scoring it is ~2 × 1,973 Gemini calls. No numbers exist for run-08 yet, which is
  why `/report` says "no model results in this bundle".
- **Blind human audit.** `public/data/audit/audit-sheet.csv` (30 items) is exported but unjudged;
  it needs a person who does not see `audit-key.json`.
- **Cost accounting.** The cache stores latency (median 2.7 s image, 4.1 s text) but no token counts,
  so per-run cost is still not measurable.
