# Decisions

Each entry records a decision that cost something and bought something. Read the
*consequence* before arguing with the decision: several of these are the reason a number
looks lower than it could.

## 1. The tolerance is never finer than 1.5 px of axis

**Context.** A log axis compresses a decade into a few dozen pixels; at 1200×760 a linear
0–100 axis spends about 260 px on the range, so one axis pixel is worth a fraction of a
unit and a value marker's own radius is around 1.5 px.

**Decision.** `line_tolerance()` (`worker/tasks/compile.py:99`) returns
`max(4.0, 1.5 × value-per-axis-pixel)`. Bar questions ask for the nearest 5 with ±3; line
peaks use the axis-derived tolerance; labels are exact after normalisation.

**Why.** Grading finer than a marker's own radius does not measure reading skill, it
measures anti-aliasing and the renderer's rounding. The same reasoning is why the generator
is not split into ever-finer value bins: a 1-unit bin would multiply the question space
while measuring noise, and a model would be marked wrong for a read a careful human could
not distinguish either.

**Consequence.** Scores are not comparable with a benchmark that grades to the unit, and a
model that reads "482" as "480" is credited — deliberately.

## 2. A variant is the scene's render, not a second image

**Context.** The first design published a clean render and a degraded copy of the same spec
beside it.

**Decision.** One image per scene. When a scene carries a variation, that variation is the
render (`worker/mix.py:scene_variation`).

**Why.** The paired design spent two images on one dashboard and diluted the variant slice
to 13.1% of items against a 30% target; it also broke the meaning of "scene", which is "one
picture a model looked at".

**Consequence.** The share of variant scenes equals the share of variant items (32.3% here),
and a variant dashboard costs one image.

## 3. The mix is a declared table, assigned by a stratified walk

**Context.** Assignment used a hash mod 100 over the run index.

**Decision.** `VARIANT_MIX` and `SCENE_SLOTS` in `worker/mix.py` are shares of 100 scenes,
walked with a per-decision step coprime with 100 over `seed % 1000`.

**Why.** The hash put the variant share at 23.5% against a table that said 30, and spread
per-archetype counts from 74 to 208 against a declared 104. A walk visits the whole table
every 100 specs.

**Consequence.** Every axis lands within a few items of its declared share on every build;
`tests/test_pack_mix.py` pins both the table and the shipped band.

## 4. Twins are excluded from the headline

**Context.** Twin halves were counted like ordinary items.

**Decision.** Twins are measured as a pair — flip rate, invariance, prior capture — and kept
out of the headline, every per-capability rate and every per-split rate.

**Why.** Counting both halves made accuracy depend on how many twins the sampler happened to
draw, so the headline moved when the sampler changed rather than when the model did.

**Consequence.** The headline is over ordinary items only, and a model that guesses
consistently is visible in the paired panel rather than in the average.

## 5. Abstention is a unit of two

**Context.** An abstention item asked for `undetermined` and was graded alone.

**Decision.** Four conditions each get a restored twin, and the unit is right only when both
halves are right.

**Why.** A refusal rate alone rewards a model that refuses everything; the restored half is
what makes refusal a claim about evidence.

**Consequence.** Abstention needs twice the items, and a text-only arm can score highly on it
by refusing — which is why the quadrant is reported beside the headline, never inside it.

## 6. Parse and transport failures are not wrong answers

**Context.** An unparsed reply was scored as an incorrect answer.

**Decision.** `worker/eval/answers.py` records `parse_failure` and a `failure_kind`; the
aggregate puts `parse_failures` and `transport_failures` in their own fields, and
`transport_failures = total − answered − skipped`.

**Why.** A model that returns prose has a format problem, and a timeout is a network
problem; both hide a real perception result if they land in accuracy. On this pack,
`line_peak` scored 0/10 because the model wrote prose — a format failure, now labelled as
one.

**Consequence.** Accuracy is "of the items answered", and the denominator is published with
it.

## 7. The pack id hashes the generator

**Context.** A rebuilt pack could keep an old score with no way to tell that the code had
changed.

**Decision.** `run.pack.id` (`worker/pack.py`) hashes the generator sources, the seed, the
spec count and the gate constants; a test asserts the committed bundle still matches.

**Why.** A score must be traceable to the code that made the pixels.

**Consequence.** Editing `worker/world|tasks|render|gates|verify|mix.py` without rebuilding
is a red suite. `worker/cli.py` is outside the hash, so changing which specs ship lands with
the next rebuild.

## 8. Pairing metadata describes the shipped bundle

**Context.** `pair_role` was published from the generator's intent.

**Decision.** `worker/cli.py` marks abstention bases, reconciles every record against the
surviving pair list, and derives `run.pairs` from that list.

**Why.** The explorer claimed "unpaired" for 27 abstention items that had twins and "paired"
for 23 composite bases whose twin had been rejected. A pair that is half-missing is not a
pair.

**Consequence.** Some items carry no `pair_role` at all, which is the truth rather than an
omission.

## 9. The gate constants are pinned; a blocked run ships as blocked

**Context.** A rebuild measured 0.626 against a 0.70 floor.

**Decision.** Keep 0.70 / 0.20, pin them with a unit test including the boundary, and publish
a blocked run with `passed: false` and its `blocked_by` reasons.

**Why.** Lowering the floor to make a run pass removes the only number that says the pack is
hard. Headroom (a cell well below the floor) is the signal that the pack rewards a better
model.

**Consequence.** The public number on a rebuild can read "blocked" while the pack is still
the best available; that is a finding, not a failure to hide.

## 10. One endpoint per arm

**Context.** A model can be reachable through several providers at different prices and
quantisations.

**Decision.** An arm names one provider, one `base_url` and one prompt version, and the
record carries all three.

**Why.** A mixed-provider average is not a measurement of a model.

**Consequence.** Two rows are only comparable when their records agree on provider, endpoint
and prompt version.

## 11. The image path in the bundle is the file on disk

**Context.** An early Groq arm resolved `/runs/...` as an absolute filesystem path, the image
silently did not load, and the arm measured text-only at 0.247 while labelled `image`.

**Decision.** Only a real on-disk file counts as an image; a test asserts that all 2,502
published paths exist.

**Why.** A silent fallback turns a text-only score into a multimodal claim.

**Consequence.** A missing image fails a test instead of quietly changing what was measured.

## 12. The case list is generated from the bundle

**Context.** `evals/meter-eval.jsonl` and the bundle could drift apart.

**Decision.** `scripts/export_eval.py` writes the case list from the bundle;
`scripts/package.py` refuses to build when they disagree item for item.

**Why.** A lab scoring a stale case list would get a number that cannot be matched to the
published pack.

**Consequence.** Packaging is two commands, never one hand-edited file.

## 13. The docs quote generated numbers only

**Context.** Counts typed into prose go stale on every rebuild, and a reader cannot tell a
stale count from a wrong one.

**Decision.** Every table in the README and in `docs/reference/numbers.md` is rendered from
`public/data/run.json` by `scripts/docs_numbers.py`; `--check` fails when a table drifts. The
CLI reference is generated from `--help` by `scripts/docs_reference.py`.

**Why.** A lab checks a claim against a file, so the file has to be the source.

**Consequence.** Editing a number by hand is reverted by the next `--write` and fails CI
until it is.

## 14. No docs site, plain Markdown with a link check

**Context.** A docs site (Docusaurus, MkDocs) is the usual answer for a pack this size.

**Decision.** `docs/` is plain Markdown following Diataxis, and the checks are scripts plus a
pytest: link resolution, generated numbers, generated CLI page.

**Why.** The pack is read on GitHub and inside a tarball; a site build adds a toolchain and a
publish step that the reader does not get, for pages that have no interactive content.

**Consequence.** No search, no versioned docs site. What CI guarantees is that no link is
broken and no number is stale — the two failures that actually mislead a reader.

## 15. The audit grades the reader's conventions, and a contested item is published

**Context.** The first completed audit (30 items, two judges) scored 19/30 and 20/30. Three
misses answered "no alarms" for a dashboard whose alarm panel is absent, two wrote `B` for
`PUMP-B`, one answered a gate tie with "equal", three read a number a step off the bar, and
one could not find the series its question names.

**Decision.** Three separate responses, not one "the pack is fine":

1. The abstention convention is printed on the sheet, in the served JSON and on `/audit`. It
   was never in the instructions, so the judges were being asked to guess it.
2. `grade()` accepts a bare pump letter when the expected label ends with that letter and no
   other label shares it. Measured on the stored answers, the model's recorded score does not
   move, so this is a false negative removed, not a threshold bent.
3. The item whose own Tier-A cross-check says *unreadable* stays in the pack, and is published
   as `contested` with its id. The audit can name a soft spot; it cannot silently rewrite the
   frozen pack.

**Why.** A grader that fails a reader who found the right bar measures answer formatting, not
perception. An item the pack itself cannot read back is a gate question, and the gate changes
with a rebuild, not with a retype of the answer.

**Consequence.** The human ceiling (the weaker judge) is the number to quote beside a model's
rate, and it is measured on the audited sample, not on the eval sample. The nine shipped
items with an unreadable Tier-A reading remain the next gate change: demote them to
abstention, or drop them, in a run that re-scores the eval and repackages — never by editing
their answers.
