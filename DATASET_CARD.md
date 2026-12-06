# METER dataset card

Pack `pk1-5df5cfbcb69a27fc`, version 1.0, built 2026-12-06T00:36:38+00:00.

## What it measures
Multimodal models reading values off synthetic control-room dashboards: bars,
gauges, thresholds, lamp and alarm counts, line-chart peaks, and compositions
that join two panels. Every item has one answer the oracle can recompute from
the spec, so a wrong answer is a model failure, not a labelling opinion.

## Composition
- 2502 published items on 384 scenes.
- 787 minimal-edit couples (a base and its twin).
- 380 abstention items, scored as units of two.
- Sealed holdout: 267 items kept in `worker/holdout (not published)`, never published.

| split | scenes | items |
|---|---|---|
| annotation-off | 40 | 179 |
| axis-shift | 14 | 101 |
| field-conditions | 50 | 311 |
| in-distribution | 249 | 1693 |
| layout-shift | 31 | 218 |

## Declared variation
| variation | share |
|---|---|
| field-conditions | 13% of scenes |
| annotation-off | 10% of scenes |
| layout-shift | 8% of scenes |
| axis-shift | 4% of scenes |

## Scoring
```
make bench MODEL=<model id> PROVIDER=<provider>
```
The harness writes one result file per run under `evals/results/`, a per-call
trace under `evals/traces/`, and books spend in a daily ledger. A run is bound
to one endpoint: a rate limit parks it, it never falls back to another provider.

## Gate
A run ships only if accuracy is at least 0.70 and the
text-only baseline is at most 0.20. The reference
model's position inside the 0.60–0.85
band is reported; a cell at or above 0.95 with n ≥ 30 is saturated and blocks the run.

## Licence
Code MIT (`LICENSE`). Images and generated data CC BY 4.0: cite this pack.

## Cite
`CITATION.cff` in this archive.

## Known limits
- Templates and palettes are fixed; a model can learn the layout family.
- Text is rendered at or above the gate floor, so tiny type is not measured.
- Difficulty is empirical from one reference model and labelled provisional.
