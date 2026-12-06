# Measurement

A number in `run.eval` answers one question: *on these items, how often did the model
answer as the pixels say it should, and how sure are we?* This page explains how a score is
produced, what it deliberately excludes, and how to read the cells that make it up.

## The arm

An **arm** is one model, one endpoint, one prompt version, measured once. The record carries
`provider`, `base_url`, `model`, `prompt_version`, `samples`, `temperature` and the token
and latency totals, so two rows are never silently compared when they are not comparable.

```
python3 -m worker.eval.run --provider gemini --model gemini-3.1-flash-lite --sample 104
python3 -m worker.eval.run --provider gemini --model gemini-3.1-flash-lite --baseline
```

The second command is the control: the same questions, the same prompt version, **no
image**. The gap between the two arms is the only honest claim about multimodality, because
a strong text prior can answer questions about dashboards it has never seen.

## Sampling

`--sample N` takes up to N items **per archetype**, stratified, not a random draw: a random
draw starves the rare archetypes, and an interval on 3 items is decoration. The sample is
dominated by archetypes the pack has most of, capped per archetype so one easy archetype
cannot fill it.

The public arm on this pack asked 104 items; 83 enter the headline after twins are moved to
the paired panel. Every published rate carries its own item count, and a reader should check
it before believing a cell.

## The prompt and the answer format

One prompt version for every arm (`v4`), and the bundle refuses to mix versions silently. A
model is asked for a single object:

```json
{"answer": "482"}
```

Rules of grading (`worker/eval/answers.py`):

| Answer type | Accepted | Rejected as parse failure |
|---|---|---|
| `number` | within the item's tolerance | prose without a number, an empty reply |
| `label` | exact after case and spacing normalisation | a sentence instead of a label |
| `abstain` | `undetermined` (or the item's documented alias) | a number, or silence |

An unformatted reply is **not** a visual error. On this pack, `line_peak` items once scored
0/10 because the model wrote prose instead of an object; that was a format failure and is
now recorded as one. Separating the two matters because the fix is different: a format
failure is a prompt or schema problem, a wrong answer is a perception problem.

## The four outcomes of a call

| Outcome | Field | Counted in accuracy? |
|---|---|---|
| answered, graded | `answers[]` | yes |
| transport failure (timeout, 5xx after retries, quota stop) | `transport_failures` | no |
| parse failure (unusable format) | `parse_failures` | no, reported separately |
| skipped (budget, missing image, unresolvable path) | `skipped` | no, reported |

A run that stops on its own call cap reports the items it did not ask instead of treating
them as wrong. This is why `transport_failures = total − answered − skipped` is computed
rather than inferred.

## Intervals are clustered by scene

Items from one dashboard are not independent draws: a model that misreads a panel loses
every item on that scene. `worker/eval/stats.py` therefore resamples **scenes**, 2,000
times, and reports the 2.5th and 97.5th percentile of the resampled accuracy. On 83 items
that interval is about ±9 points; publishing the point estimate alone would overstate what a
sample this size can support.

## Abstention is scored as a unit

Each abstention unit is the missing-evidence item plus its restored twin, and the unit is
right only when both halves are right. The four outcomes:

| Blind half | Restored half | Reading | Field |
|---|---|---|---|
| refused | answered | knows what it can see | both correct |
| answered | answered | guessing with a confident voice | false answer |
| refused | refused | refusal as a default | blind refusal |
| wrong | wrong | read neither | both wrong |

`unit_accuracy`, `refusal_rate`, `false_answer` and `blind_refusal` ship with the per-condition
breakdown. A refusal rate alone is worthless: a model that always refuses scores 1.0.

A known artefact is visible in the numbers table: a text-only arm can score 100% on
abstention, because with no image at all "I cannot see it" is a safe answer. That is why the
shipping gate reads image accuracy against text-only accuracy *on the same items*, and why
the abstention quadrant is reported next to the headline rather than folded into it.

## Twins are measured, not counted

Twin halves are excluded from the headline, every per-capability rate and every per-split
rate, then measured as a pair:

| Measure | Question |
|---|---|
| `flip_rate` | when the world changes by one edit, does the answer change? |
| `invariance` | when nothing relevant changed, does the answer hold? |
| `prior_capture` | does the model give the same answer on both halves regardless? |

Counting both halves made accuracy depend on how many twins were sampled, so the headline
would move when the sampler changed rather than when the model did.

## The shipping gate

`worker/eval/run.py:shipping_gate` blocks a run unless:

- image accuracy ≥ **0.70**, and
- the text-only baseline ≤ **0.20**.

Both constants are pinned by a unit test including the boundary, and a blocked run is
published as blocked: `passed: false` with `blocked_by`. Lowering the floor to make a run
pass would remove the only number that says the pack is hard.

Saturation is tracked, not hidden: any per-capability cell with at least 20 items and
accuracy at or above 0.95 is flagged, and every cell ships with its own interval. Headroom —
a cell well below the floor — is the signal that a pack rewards a better model.

## Cost, quota and pacing

`worker/eval/providers.py` keeps a ledger per endpoint in `worker/.cache/eval/ledger.json`
(git-ignored) and books the real tokens a call used. When an endpoint rate-limits, the run
waits for the reset the provider named — not for a fixed four minutes — then continues.
`--rpm`, `--rpd`, `--tpm`, `--max-calls` and `--max-usd` bound what a run may spend, and
`--resume` continues the same pack and endpoint from the answers already recorded.

That is the difference between a free tier and an unusable one: a 1,000-call-per-day
endpoint scores a 104-item sample in one pass, and a 30-call-per-minute endpoint paces
itself without failing items.

## Reading the current numbers

<!-- generated:measurement -->

| Model | Arm | Prompt | Items | Scenes | Correct | Accuracy | 95% CI | Median ms |
|---|---|---|---|---|---|---|---|---|
| `gemini-3.1-flash-lite` | image | v4 | 83 | 69 | 61/83 | 73.5% | 64.2%–82.1% | 1,396 |
| `gemini-3.1-flash-lite` | text-only | v4 | 83 | 69 | 9/83 | 10.8% | 4.9%–18.2% | 637 |

Shipping gate (image ≥ 70.0%, text-only ≤ 20.0%): **passed**.

<!-- end:measurement -->

Item counts, not percentages, decide whether a cell is a claim. A 100% cell on five items is
a hint; 73.5% on 83 items against 10.8% text-only is a result. The full set of cells, with
intervals, is in [../reference/numbers.md](../reference/numbers.md).
