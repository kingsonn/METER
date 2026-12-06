# Architecture

METER is a generator with a proof, a bundle, and a scorer. This page explains how the
modules divide that work, why the boundaries sit where they do, and what breaks if one of
them is skipped.

## One picture, six questions, four witnesses

```
seed ─► spec ─► items ─► pixels ─► witness ─► gate ─► bundle ─► score
```

Each arrow is a module boundary, and each boundary exists because something went wrong
across it before:

| Boundary | What must not cross it | Why |
|---|---|---|
| spec → render | the renderer may not invent values | a bar height that is not in the spec cannot be graded |
| spec → items | item text may not contain the answer's number | a leak turns the question into OCR |
| render → oracle | the oracle sees pixels and geometry, never the spec's answer | two independent answers are the point of G3 |
| gate → bundle | nothing ships rejected, and rejections ship as counts | a lab must be able to see what was refused |
| bundle → scorer | the scorer reads the bundle, not the renderer | a score must be reproducible from the published file |

## Modules and their jobs

### `worker/world/spec.py` — the world

A `DashboardSpec` is a typed description of one screen: four panels (bars, line, gauge,
alarms) plus header chrome, a unit, an axis (linear or log, with range), a threshold line
and a seed. It owns the numbers, not the pixels.

Two construction rules are worth knowing because they decide what is answerable:

- **Peak separation.** Spikes in the line series are separated so the peak marker is never
  half-covered by a second point. A covered peak is a question with two answers.
- **Headroom for the limit.** A "below" seed keeps the peak under about 60% of the ceiling,
  so a threshold line can sit above the peak and "is the peak above the limit?" has both
  outcomes in the pack. Without this, every threshold item would answer "no".

### `worker/tasks/compile.py` — the questions

Each spec compiles to between one and six items across eleven archetypes. Every item
carries:

- `question` — the text a model sees;
- `answer` — derived from the same floats the renderer used;
- `answer_type` — `number`, `label` or `abstain`;
- `tolerance` — how far a numeric answer may be and still be right;
- `program` — for compositional items, the typed expression that produced the answer, which
  is what lets `/tasks` show *constructed vs oracle* and what G7 prunes.

`line_tolerance()` (`worker/tasks/compile.py:99`) is the most consequential function here:
it converts one axis pixel into a value and sets the tolerance to `max(4.0, 1.5 ×
value-per-pixel)`. A log axis compresses a decade into a few dozen pixels, so the same 40
units are worth a different number of pixels on every scene; the tolerance follows the
render, not a constant. See [decisions.md](decisions.md) for why 1.5 px is the floor.

### `worker/render/scene.py` — the pixels

Pillow draws the panels and returns two things: the PNG bytes and a **calibration
manifest** of rectangles — bar slots, plot frame, needle polygon, tick pixel positions,
label boxes with font size and contrast. The manifest is geometry, not answers, and it is
what makes an independent pixel read possible.

Render options (`degrade_kind`, `annotate`, `layout`) are the variation axes; they are
described in [variation.md](variation.md).

### `worker/verify/` — the witnesses

| Module | Reads | Answers |
|---|---|---|
| `oracles.py` | the PNG plus the manifest geometry | the item's question, from pixels alone |
| `tiera.py` | a coarse, separately written read (panel hint + axis frame) | the same question, from a different implementation |
| `inject.py` | a mutated spec | whether the answer moved in the direction the mutation predicts |
| `dedupe.py` | 16×16 dHash of the clean render | whether two scenes are the same picture |

Tier A is deliberately weaker than the oracle and only covers specs whose seed is a
multiple of 4 — it is a *cross-check against a different mistake*, not a second renderer.
At 8×8 the gradient hash separated layout families rather than images (two dashboards that
differed in every bar sat 2–4 bits apart), so scene identity uses 16×16 with a distance
threshold of 8.

### `worker/gates/admission.py` and `worker/cli.py` — the gate

`admission.py` holds the item-level gates (G1, G2, G3, G7) and the balance rule (G5);
`cli.py` holds the scene-level decisions that need whole-pack context: cross-scene
discrimination (G4), which specs ship, abstention base marking, and pair reconciliation.
The split is by what a gate needs to see: an item's own render on one side, the rest of the
pack on the other.

### `worker/pack.py` — identity

`run.pack.id` hashes the generator sources, the seed, the spec count and the gate
constants. Two builds from the same sources produce the same id; any edit to the generator
changes it. `tests/test_pack_and_stats.py` asserts that the committed bundle still matches
the current sources, which is why "edit the generator and forget to rebuild" is a red
suite rather than an untraceable score.

### `worker/eval/` — the scorer

| Module | Job |
|---|---|
| `run.py` | sample, ask, grade, aggregate, apply the shipping gate |
| `providers.py` | endpoint catalogue, price, quota ledger, retry and pacing |
| `answers.py` | extract and normalise an answer; classify a failure |
| `stats.py` | cluster bootstrap over scenes |
| `paired.py` | flip rate, invariance, prior capture for twin pairs |

The scorer is the only module that talks to a network. It reads the bundle, writes back
into `run.eval`, and never touches the images or the generator.

## The bundle is the contract

`public/data/run.json` is the whole product: `run` (identity, funnel, verification,
`eval`), `tasks` (every item), `pairs`, `gates`, `rejects`, `facets`, `rejected`. The
console, the case list, the packaging script and the scorer all read it. Field-by-field
reference: [../reference/bundle.md](../reference/bundle.md).

Two consequences follow, and both are enforced:

- **The bundle is self-describing.** `run.image_size`, `run.pack.id`, `run.mix`,
  `run.holdout` and `run.eval.prompt_version` are inside the file, so a reader never needs
  an external note to interpret a number.
- **The case list is a view.** `scripts/export_eval.py` writes `evals/meter-eval.jsonl`
  from the bundle, and `scripts/package.py` refuses to build when the two disagree item
  for item.

## Determinism

A build is a pure function of `(sources, seed, specs)`. Nothing samples a corpus, downloads
an image or reads the clock into the pack. The same arguments give the same pixels and the
same answers, which is what makes `--specs 24 --seed 99` a useful smoke test and what makes
the pack id meaningful.

## Failure modes and what happens

| Failure | What the system does | Where |
|---|---|---|
| a render is unreadable | counted in `run.tier_a.unreadable`, never as an oracle disagreement | `tiera.py`, `run.tier_a` |
| a twin does not flip its answer | the pair is dropped and the base is dropped with it | G4, `cli.py` |
| one answer dominates an archetype | items are dropped until no answer exceeds `max(2 items, 45%)` | G5, `balance()` |
| a clause in the question is decorative | the pruned program is evaluated; if it still answers, the item is rejected | G7, `check_effective()` |
| a model returns prose | recorded as `parse_failure`, excluded from accuracy | `answers.py` |
| the endpoint rate-limits | the run waits for the reset the provider named, then resumes | `providers.py` |
| the daily quota is gone | the run stops, reports what it asked, and stays resumable | `--resume` |
| the case list and the bundle disagree | the tarball is not built | `scripts/package.py` |

## What is intentionally not here

- No database and no service: the bundle is a file, and the console is a static read of it.
- No training and no model hosting: METER measures endpoints, it does not serve them.
- No human labelling pipeline: the constructive answer plus the pixel oracle replace it,
  and the human audit is a sample check, not the source of truth.
