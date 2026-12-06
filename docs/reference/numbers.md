# Numbers

Every table on this page is generated from `public/data/run.json` by
`scripts/docs_numbers.py`. Do not edit them by hand: run
`python3 scripts/docs_numbers.py --write` after a rebuild, and `--check` to see whether a
table has drifted.

What the numbers describe: pack `run-08`, seed 8, prompt version `v4`. The bundle records
its own identity (`run.pack.id`), so a table can always be matched to the pack it came
from.

## The pack

<!-- generated:pack -->

| Measure | Value |
|---|---|
| Pack id | `pk1-5df5cfbcb69a27fc` |
| Generator hash | `7bdd52d03b24536b` |
| Seed | 8 |
| Specs generated | 480 |
| Items published | 2,502 |
| Scenes (one dashboard image each) | 384 |
| Images published | 1,551 |
| Items per scene (min / median / p90 / max) | 3 / 6 / 9 / 13 |
| Minimal-edit twin pairs | 787 |
| Abstention units (two items each) | 190 |
| Sealed holdout | 267 items from 96 specs |
| Human audit sheet | 30 items |
| Image size | 1200×760 px |

<!-- end:pack -->

## The build funnel

<!-- generated:funnel -->

| Stage | In | Out | Note |
|---|---|---|---|
| specs | 480 | 480 | typed world spec per scene |
| candidates | 480 | 2,730 | questions compiled from each spec |
| admitted | 2,730 | 2,502 | yield 91.6% |
| renders | — | 1,643 | clean render plus one per variant scene |
| published images | 1,643 | 1,551 | one per published scene |

<!-- end:funnel -->

## What the gates rejected

<!-- generated:gates -->

| Gate | Name | What it refuses | Rejected |
|---|---|---|---|
| G1 | Legibility | All labels >=10px, within panel, contrast >=3.0 (primary >=4.5) | 0 |
| G2 | Evidence sufficiency | Every hop's evidence present, unclipped, and the oracle can read it | 16 |
| G3 | Dual provenance | Constructed answer equals pixel-derived answer within tolerance | 26 |
| G4 | Discrimination | Minimal-edit twin flips the answer; no scene repeats another scene's pixels | 76 |
| G5 | Answer balance | No single answer exceeds max(2 items, 45% of its archetype) | 106 |
| G6 | Text-only baseline | measured after model run (text-only prompt) | 0 |
| G7 | Effective question | No pruned program (drop a clause / force the other branch) reproduces the answer | 4 |
| — | **Total rejected** | 228 of 2,730 candidates |  |

<!-- end:gates -->

## How the variation is spread

Declared shares are shares of the 100-scene mix table in `worker/mix.py`; scenes and items
are counted from the published bundle. The variant total is what a model actually meets.

<!-- generated:mix -->

| Axis | Declared share of scenes | Scenes | Items | Share of items |
|---|---|---|---|---|
| in-distribution | 65.0% (remainder) | 249 | 1,693 | 67.7% |
| field-conditions | 13.0% | 50 | 311 | 12.4% |
| annotation-off | 10.0% | 40 | 179 | 7.2% |
| layout-shift | 8.0% | 31 | 218 | 8.7% |
| axis-shift | 4.0% | 14 | 101 | 4.0% |
| **variant total** | 30.0% | 135 | 809 | 32.3% |

<!-- end:mix -->

## Items by archetype

<!-- generated:archetypes -->

| Archetype | Items | Answer type | Capability |
|---|---|---|---|
| abstain | 380 | abstain | abstention |
| abstain_restored | 380 | label | abstention control |
| gauge_gated_rank | 226 | label | compositional |
| gauge_zone | 190 | label | zone classification |
| series_higher_peak | 187 | number | compositional |
| bar_read | 171 | number | direct read |
| bar_rank | 157 | label | comparison |
| light_count | 156 | number | counting |
| threshold | 143 | label | threshold judgement |
| alarm_gated_lights | 132 | number | compositional |
| alarm_count | 130 | number | counting |
| line_peak | 130 | number | chart extraction |
| bar_above_peak | 120 | number | compositional |

<!-- end:archetypes -->

## The measurement

<!-- generated:measurement -->

| Model | Arm | Prompt | Items | Scenes | Correct | Accuracy | 95% CI | Median ms |
|---|---|---|---|---|---|---|---|---|
| `gemini-3.1-flash-lite` | image | v4 | 83 | 69 | 61/83 | 73.5% | 64.2%–82.1% | 1,396 |
| `gemini-3.1-flash-lite` | text-only | v4 | 83 | 69 | 9/83 | 10.8% | 4.9%–18.2% | 637 |

Shipping gate (image ≥ 70.0%, text-only ≤ 20.0%): **passed**.

<!-- end:measurement -->

Accuracy is over answered items only; parse and transport failures are reported in their
own fields, never as wrong answers. The interval is a cluster bootstrap over scenes.

### By capability

<!-- generated:capability -->

| Capability | Items | Image accuracy | 95% CI | Text-only |
|---|---|---|---|---|
| abstention | 9 | 66.7% | 33.3%–100.0% | 100.0% |
| chart extraction | 4 | 50.0% | 0.0%–100.0% | 0.0% |
| comparison | 5 | 100.0% | 100.0%–100.0% | 0.0% |
| compositional | 29 | 58.6% | 37.9%–75.9% | 0.0% |
| counting | 14 | 92.9% | 81.2%–100.0% | 0.0% |
| direct read | 6 | 100.0% | 100.0%–100.0% | 0.0% |
| threshold judgement | 9 | 88.9% | 66.7%–100.0% | 0.0% |
| zone classification | 7 | 57.1% | 14.3%–85.7% | 0.0% |

<!-- end:capability -->

### By split

<!-- generated:splits -->

| Split | Items | Image accuracy | 95% CI |
|---|---|---|---|
| annotation-off | 8 | 62.5% | 33.3%–87.5% |
| axis-shift | 11 | 72.7% | 55.6%–88.9% |
| field-conditions | 8 | 75.0% | 33.3%–100.0% |
| in-distribution | 56 | 75.0% | 63.2%–85.7% |

<!-- end:splits -->

### Abstention units

Each unit is the missing-evidence item plus its restored twin; the unit scores only when
both halves are right.

<!-- generated:abstain -->

| Condition | Units | Both correct | Answered blind | Refused both | Both wrong | Unit accuracy |
|---|---|---|---|---|---|---|
| blank | 6 | 5 | 0 | 1 | 0 | 83.3% |
| contradiction | 1 | 0 | 1 | 0 | 0 | 0.0% |
| field_absent | 1 | 0 | 0 | 0 | 1 | 0.0% |
| occluded | 1 | 0 | 1 | 0 | 0 | 0.0% |
| **all units** | 9 | 5 | 2 | 1 | 1 | 55.6% |

<!-- end:abstain -->

### Twin-pair behaviour

<!-- generated:pairs -->

| Pair measure | Value |
|---|---|
| Twin pairs in the scored sample | 9 |
| Pairs where both halves were answered correctly | 5 |
| Pairs that flipped on the edit | 7 (77.8%) |
| Flip-rate 95% CI | 44.4%–100.0% |
| Pairs with the identical answer on both halves | 2 |

<!-- end:pairs -->

## The blind audit

The 30-item sample was filled by two judges independently and scored against the sealed key.
The human ceiling is the weaker judge: an item a careful person cannot answer is not evidence
about a model.

<!-- generated:audit -->

| Blind audit | Result |
|---|---|
| Items audited (one per archetype) | 30 |
| Rows judged | 30 |
| Judge 1 | 21/30 (70.0%) |
| Judge 2 | 22/30 (73.3%) |
| Agreement between the two judges | 93.3% |
| Human ceiling (the weaker judge) | 70.0% |
| Misses by cause | contested 1, off-format 1, protocol 3, reading 3 |
| Items its own pixel cross-check called unreadable | 1 |
| Graded sheet | `audit-sheet-completed.csv`, sha256 `485cedfa59dc…` |

<!-- end:audit -->

## What the build verified

<!-- generated:verification -->

| Verification | Result |
|---|---|
| Tier A vs pixel oracle: compared | 362 |
|   agree with the oracle | 336 (92.8%) |
|   disagree — the item does not ship | 26 |
|   render unreadable — counted apart | 9 |
| Tier A sample | 14.5% of shipped tasks (501 tasks from specs whose seed % 4 == 0) |
| Tier A limitation | it reads only the panel hint and the axis frame, so it is a cross-check, not a re-implementation of the renderer |
| Fault injections detected | 72/72 (100.0%) |
| Clean controls unchanged | 72 (100.0%) |
| Cross-scene duplicate scenes admitted | 0 |
| Same-scene sibling pairs (by design) | 1,190 |
| Minimal-edit pairs published | 557 |

<!-- end:verification -->

## Reading these numbers honestly

- **Item count before percentage.** 83 answered items put a 95% interval at roughly ±9
  points. A 100% cell on 5 items is not a capability claim.
- **The headline is a sample.** The public arm answered 83 of the 104 sampled items; the
  pack has 2,502. Per-capability and per-split cells are smaller still.
- **Twins are not in the headline.** They are measured by the flip rate in the paired
  panel, because counting both halves makes accuracy depend on twin sampling.
- **A blocked gate is a published result.** `passed: false` with `blocked_by` is the honest
  output of a run that does not clear the floor; the numbers above are not filtered to look
  better.
- **The sealed arm is not here.** `--sealed` scores `worker/holdout/` and writes to
  `run.eval.sealed`; it never enters this page or the gate.
