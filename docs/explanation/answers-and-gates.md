# Answers and gates

A synthetic benchmark fails in one of two ways: the label is wrong, or the question can be
answered without looking. METER spends most of its build cost on preventing both. This page
describes how an answer is produced, how it is proven, and what each gate refuses.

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

## 1. The constructive answer

The answer comes from the spec, not from a person:

```
spec.line.values[11]        → 482.0
compile(line_peak)          → "482", tolerance 8.0, answer_type number
```

That is why nothing in the pack is a labelling opinion: the same floats decide the bar
height, the tick position and the answer. Three properties follow:

- **No drift.** The renderer cannot draw a value the answer does not contain.
- **No leak.** The question text is generated from the spec but never contains the answer
  number: `bar_read` asks about a bar by label, not by value.
- **Gradable tolerance.** The tolerance is derived from the rendered axis, not chosen by
  hand (see below).

### Tolerance: the finest a render can honestly support

`worker/tasks/compile.py:99` turns one axis pixel into a value and sets

```
tolerance = max(4.0, 1.5 × value-per-axis-pixel)
```

- A log axis compresses a decade into a few dozen pixels, so 40 units can be one pixel.
- A linear axis at 1200×760 gives 0–100 over about 260 px, so a marker's own radius is
  around 1.5 px.
- Grading finer than that measures anti-aliasing, not reading skill.

Bar questions ask for the nearest 5 with a tolerance of ±3; line peaks use the axis-derived
tolerance; labels must match exactly after case and spacing normalisation; `abstain` items
expect `undetermined`.

## 2. The pixel oracle

`worker/verify/oracles.py` answers the same question from the PNG:

- the bar's top edge found against the plot frame and the tick positions;
- the point's y from the series polyline against the axis mapping;
- the needle's angle from the drawn polygon against the zone arcs;
- the limit line's pixel row against the plotted peak;
- the alarm rows and chips counted from their drawn rectangles.

It never sees the spec's answer. G3 compares the two.

## 3. Tier A: a second, independent read

`worker/verify/tiera.py` implements the read a second time, deliberately coarsely (panel
hint plus axis frame only), for the subset of specs whose seed is a multiple of 4 — about
14.5% of shipped items. It exists to catch a bug shared by the oracle and the renderer, not
to duplicate the oracle.

| Tier A outcome | Meaning | Effect on the pack |
|---|---|---|
| agree | both reads gave the graded answer | the item is eligible |
| disagree | one of the two is wrong | the item does not ship |
| unreadable | the render could not be read at all | counted apart; it says nothing about agreement |

## 4. Fault injection

`worker/verify/inject.py` mutates a spec in named ways and requires the oracle's answer to
move in the predicted direction:

| Mutation | Expected |
|---|---|
| move a bar by more than the tolerance | the answer changes |
| cross a gauge zone edge | the zone label changes |
| flip a lamp state | the count changes |
| shift the line peak | the peak label changes |
| blank the alarm panel | the answer becomes `undetermined` |

An injection that does not move the answer is a broken question — the item would be
answerable by a shortcut — and it fails the build. Clean controls are run alongside so a
"detection" cannot come from an oracle that changes its answer on everything.

## 5. Twin pairs

Most scenes carry a second item with one minimal edit:

- **boundary twin** — a gauge needle moved across the nearest zone edge by under one unit;
- **value twin** — the same label at a value far enough away that the tolerance bands do not
  touch.

The pair must flip the answer. A twin that does not flip means the answer is insensitive to
the change, and G4 drops the twin *and* its base: publishing one half of a broken pair would
let a shortcut answer both.

Pairing metadata is published only for tasks whose partner survived admission, and
`run.pairs` is derived from the surviving list. The earlier behaviour — publishing the
generator's intent — claimed "unpaired" for 27 abstention items that had twins and "paired"
for 23 bases whose twin had been rejected.

## 6. Abstention units

Abstention is not an item; it is a **unit of two**:

| Condition | The blind half | The restored half |
|---|---|---|
| `blank` | the alarm panel is empty | the same panel with rows |
| `occluded` | alarm chips are masked | chips visible |
| `field_absent` | gauge bands are not drawn | bands drawn |
| `contradiction` | the CRIT badge disagrees with the chip count | badge agrees |

G2 checks the condition actually holds in the manifest — a "blank" item that still shows
rows, or a "contradiction" that agrees, is rejected rather than shipped as a soft question.
Scoring reads the pair, not the item: see
[measurement.md](measurement.md#abstention-is-scored-as-a-unit).

## 7. Scene identity

`worker/verify/dedupe.py` hashes the clean render at 16×16 (dHash) with a distance threshold
of 8.

- A **cross-scene** match means two "different" dashboards are the same picture: G4 fails
  and the later scene is dropped whole.
- A **same-scene** match is a twin, an out-of-distribution clone or an abstention base — by
  design, and reported as `run.duplicates.sibling_pairs`.

8×8 was tried and rejected: it separated layout families rather than images, and two
dashboards that differed in every bar sat 2–4 bits apart.

## 8. The seven gates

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

Details a reader should not have to infer:

- **G1 Legibility.** Every label is checked against its panel rect for containment, minimum
  glyph size and contrast, with a stricter floor for degraded renders
  (`DEGRADED_GLYPH_PX`, `DEGRADED_CONTRAST`). Header chrome is checked but exempt from the
  containment rule.
- **G2 Evidence sufficiency.** Every hop of a compositional question must have rendered
  evidence. A blank second panel makes the second half unanswerable, and an item whose
  evidence is hidden is unfair rather than hard.
- **G3 Dual provenance.** Constructed and pixel answers must agree within tolerance; the
  bundle keeps `constructed`, `oracle` and `delta` for every item, which is what `/tasks`
  displays.
- **G4 Discrimination.** A twin must flip its answer, and no scene may repeat another
  scene's pixels.
- **G5 Answer balance.** No single answer may exceed `max(2 items, 45% of its archetype)`.
  Without it, one label ("nominal") can become a guess.
- **G6 Text-only baseline.** A measurement gate applied after a model run, not a build gate:
  the pack is not shippable if a text-only prompt scores above 0.20.
- **G7 Effective question.** For each compositional item, every clause is pruned and the
  pruned program is evaluated on the same spec. If any pruning still yields the answer, the
  clause is decorative and the item is rejected. This is the gate that stops
  "how many bars are above the 70% limit" from being answered by counting bars.

## 9. Human audit and the sealed arm

- **Audit sheet.** `public/data/audit/audit-sheet.csv` holds a sample with no answers;
  `data/audit/audit-key.json` holds the key outside the sheet. `audit-grade` scores a
  filled sheet, records the verdict as `run.audit.grade` and reports the weaker judge as the
  human ceiling, so one bad archetype cannot hide behind a good average. Procedure:
  [../how-to/audit-the-pack.md](../how-to/audit-the-pack.md).
- **The convention is part of the question.** A panel that is not drawn is answered
  `undetermined`; a pump may be named by its letter when no other pump carries it. Both are
  stated in the served sheet and on `/audit`, because a judge who is not told the first will
  read a missing alarm panel as "no alarms" and lose the item for the wrong reason.
- **Every miss gets a cause** — `protocol`, `off-format`, `reading` or `contested` — and a
  `contested` row means the item's own Tier-A cross-check called it unreadable. Those items
  ship with a definite answer; the audit names them instead of hiding them.
- **A stale key is an error.** `audit_ceiling` refuses a key that does not seal every row of
  the sheet: a key from an earlier pack used to grade a finished audit to nothing and report
  a null ceiling, which reads like a completed audit.
- **Sealed arm.** `worker/holdout/` holds items whose answers never enter the bundle, the
  case list or the tarball. `--sealed` scores them into `run.eval.sealed`, apart from the
  public headline and the gate. That is what makes the public number checkable for
  overfitting.

## Where to look in the code

| Claim | Code |
|---|---|
| constructive answer and tolerance | `worker/tasks/compile.py` |
| pixel read | `worker/verify/oracles.py` |
| second read | `worker/verify/tiera.py` |
| injections | `worker/verify/inject.py` |
| scene identity | `worker/verify/dedupe.py` |
| gates | `worker/gates/admission.py`, `worker/cli.py` |
| audit | `worker/cli.py audit-grade`, `worker/audit.py` |
