# METER — a visual task factory for control-room dashboards

**M**ultimodal **E**valuation of **T**elemetry, **E**vidence and **R**eferences.

<!-- generated:headline -->

METER ships **2,502 items** across **384 dashboard images**, **787 minimal-edit twin pairs**, **380 abstention items in 190 units**, and **809 variant items (32.3%)** built from 480 specs by seed 8.

<!-- end:headline -->

METER is not a photo album of dashboards. It is the factory that makes them, the gates
that prove the answers, and the scorer that measures whether a model can read an
operations screen — or only the text printed on it.

## If you are here to score a model, start here

Three steps, in this order. Nothing below needs an account, an API key or a network call
until step 3 calls a model: the pack, its answers and the grader are all in this repository.

**1. Look at what you would be scoring.** The shipped pack is `pk1-5df5cfbcb69a27fc`: 2,502
items over 384 dashboards, each item a real question with an answer proven from the pixels.
`/tasks` shows every item with its image, question, accepted answer and tolerance; `/report`
shows the measurement, the intervals and where models break; `/audit` is the blind human
sheet. Run the console from a clone with `npm install && npm run dev`, or open the deployed
build.

**2. Take the files you need.** Every artifact is served by the console at the path in the
first column, and is also in the repository at the same path:

| File | Size | What it is |
|---|---|---|
| [`public/downloads/meter-eval.jsonl`](public/downloads/meter-eval.jsonl) | 763 KiB | the 2,502 cases: id, image path, question, answer, tolerance |
| [`public/downloads/manifest.json`](public/downloads/manifest.json) | 246 KiB | sha256 and size of every file in the archive, plus the pack id |
| [`public/data/run.json`](public/data/run.json) | 3.8 MiB | the bundle the console reads: items, twin pairs, gates, eval record |
| [`public/data/audit/audit-sheet.csv`](public/data/audit/audit-sheet.csv) | 3.2 KiB | the blind human sample, 30 items, no answers |
| [`public/downloads/DATASET_CARD.md`](public/downloads/DATASET_CARD.md) | 2.0 KiB | what the pack is, what it is not, and how it was made |
| [`public/downloads/CITATION.cff`](public/downloads/CITATION.cff) · [`LICENSE`](public/downloads/LICENSE) | 1.6 KiB | how to cite it, and what you may do with it |

The whole pack as one file — every PNG, the bundle, the grader, the card — is
`dist/meter-1.tar.gz`, 64.6 MiB (67.7 MB). It is not committed, because it is a build of what
is already here: `make pack` writes it and `make check` proves two builds agree. Its sha256,
size and per-file hashes are in `manifest.json` under `archive` and `files`; check a download
against them with `sha256sum dist/meter-1.tar.gz`. The console serves the same 1,551 images
from `public/runs/run-08/`.

**3. Score your model.** One command, any provider, any OpenAI-compatible server reached
with `BASE_URL`:

```bash
make bench MODEL=gemini-3.1-flash-lite ARGS='--dry-run'   # build the requests, call nothing
make bench MODEL=gemini-3.1-flash-lite PROVIDER=gemini    # call the model on the whole pack
```

The key comes from the environment (`GEMINI_API_KEY`, `GROQ_API_KEY`, …), never from a flag.
A run publishes its record into the bundle it read, so scoring the shipped pack replaces the
record in `public/data/run.json`, even with `--limit 3`; `git checkout public/data/run.json`
puts the shipped one back, and `make factory` gives you a pack of your own to score instead.
A run keeps inside a quota: `--sample 12` caps items per archetype, `--limit 40` caps calls,
`--rpm`/`--rpd`/`--tpm` cap the rate, `--max-calls` stops hard, and `--concurrency` is the
parallelism. Each run writes a record with the accuracy, its scene-clustered interval, the
per-capability split, the abstention-unit score, the twin flip rate, and parse and transport
failures counted apart from a wrong answer.

Answers produced anywhere else are graded without calling a model:

```bash
python3 -m worker.grade --bundle public/data/run.json --predictions answers.jsonl
```

`answers.jsonl` is one `{"id": "<task id>", "answer": "<string>"}` per line. The full walkthrough
is [docs/how-to/score-your-model.md](docs/how-to/score-your-model.md); what a score means is
[docs/explanation/measurement.md](docs/explanation/measurement.md); shipping the pack to a lab
is [docs/how-to/package-and-ship.md](docs/how-to/package-and-ship.md).

## What METER is for

A multimodal model that scores well on chart benchmarks usually has one trick: read the
number label. Turn that label off, put glare on the panel, shift the layout, or ask a
question whose answer is not printed anywhere, and the same model collapses. Benchmarks
that ship one clean picture per chart cannot see that collapse, and a saturated benchmark
tells a lab nothing.

METER answers one question, per item, with a traceable answer:

> Given this dashboard image, can the model read the value, the zone, the limit and the
> crossing — and does it know when the image does not say?

Three things make the answer usable rather than decorative:

- **The answer is constructed, not opinionated.** Each item is compiled from a typed
  `DashboardSpec` that owns every bar height, needle angle, limit line and axis. The
  question is generated from that spec, and a second, independent path (pixels) has to
  agree before the item ships.
- **Every item survives seven gates or is thrown away.** Legibility, evidence sufficiency,
  constructed-versus-pixel agreement, cross-scene discrimination, answer balance, the
  text-only baseline, and whether the question is still answerable when a clause is pruned.
  Rejection counts ship with the bundle, so a lab can see what the factory refused.
- **Measurement is separated from the pack.** Twins, abstention units, parse failures and
  transport failures are reported apart from "the model read it wrong", so a score moves
  for reasons the reader can name.

## Who it is for

| Reader | What they use it for |
|---|---|
| Model team at a lab | a fresh, hard, non-saturated set with per-capability failure detail |
| Evaluation / trust team | a pack with a documented provenance chain, a sealed arm and an audit trail |
| Product team | the divide between "reads annotations" and "reads geometry", on dashboards their users actually see |
| Dataset reviewer | the gates, the mix table, the human audit sheet and the fault injection |

## What a lab actually receives

| Artifact | Where | What it is |
|---|---|---|
| Frozen bundle | `public/data/run.json` | pack id, every item, every gate, every rejection, the measurement |
| Images | `public/runs/<run>/` | one PNG per scene, referenced by the bundle |
| Case list | `evals/meter-eval.jsonl` | the same items as a scoring file, one JSON per line |
| Sealed holdout | `worker/holdout/` (never in git) | answers held back from the public headline |
| Human audit sheet | `public/data/audit/audit-sheet.csv` + `data/audit/audit-key.json` | a sample a person can check by eye, with a hidden key |
| Distributable | `dist/meter-1.tar.gz` + `dist/manifest.json` | what a lab downloads: bundle, images, licence, card, citation |
| Scorer | `python3 -m worker.eval.run` | scores any endpoint, writes the record into the bundle |
| Console | `npm run dev` → `/`, `/tasks`, `/report`, `/audit` | the same facts as pages you can click |

## Install and first success (five minutes)

Requires Python 3.11+, Node 18+.

```bash
git clone https://github.com/kingsonn/METER.git && cd METER
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
npm install
npm run dev
```

Open <http://localhost:3000>. `/` is the run summary, `/tasks` is the item browser
(`/tasks?q=8001` matches id, question, answer or capability), `/report` is the measurement,
`/audit` is the human audit. The pack is committed, so the console works before you build
anything.

First success without a browser — rebuild the pack from its seed and diff the result:

```bash
python3 -m worker.cli build --run-id demo --specs 24 --seed 99 \
  --out /tmp/demo/run.json --images-dir /tmp/demo/img
```

The same seed and spec count always produce the same pixels and the same answers. That is
the property a reviewer checks first, and `--specs 24 --seed 99` is small enough to build in
about 40 seconds.

## Architecture

```
seed ─► world.spec ─► tasks.compile ─► render.scene ─► verify ─► gates.admission ─► bundle
                                        (Pillow)       oracles    G1..G7          run.json
                                                       tier A                    + PNGs
                                                       inject                        │
                                                       dedupe                        ▼
                                                              eval.run ─► providers ─► answers ─► stats ─► eval block
                                                                 (prompt v4)  (quota)   (grading)  (cluster CI)
```

```mermaid
flowchart LR
  S[seed + run id] --> W[world/spec.py<br/>typed DashboardSpec]
  W --> C[tasks/compile.py<br/>question + constructive answer + tolerance]
  C --> R[render/scene.py<br/>Pillow pixels + calibration manifest]
  R --> V1[verify/oracles.py<br/>read the PNG back]
  R --> V2[verify/tiera.py<br/>second oracle implementation]
  R --> V3[verify/inject.py<br/>fault injection]
  R --> V4[verify/dedupe.py<br/>dHash scene identity]
  V1 --> G[gates/admission.py<br/>G1..G7]
  V2 --> G
  V3 --> G
  V4 --> G
  G --> B[(public/data/run.json<br/>+ public/runs/*.png)]
  B --> U[Next.js console<br/>/ /tasks /report /audit]
  B --> E[eval/run.py<br/>prompt v4 scoring]
  E --> M[(run.eval<br/>accuracy, CI, pairs, gate)]
  B --> P[scripts/package.py<br/>dist tarball + manifest]
```

| Layer | Module | Responsibility |
|---|---|---|
| World | `worker/world/spec.py` | typed scene: panels, bars, line series, gauge, lamps, threshold line, axis |
| Tasks | `worker/tasks/compile.py` | turn a spec into 1–6 items with constructive answers, tolerance, tie rule |
| Render | `worker/render/scene.py` | draw the PNG and emit a calibration manifest (geometry in pixels) |
| Verify | `worker/verify/oracles.py` | answer each item from the pixels, independently of the spec |
| Verify | `worker/verify/tiera.py` | a second, deliberately independent read of the same pixels |
| Verify | `worker/verify/inject.py` | mutate the spec in named ways; a correct oracle must produce a different answer |
| Verify | `worker/verify/dedupe.py` | 16×16 dHash scene identity, within-scene and cross-scene |
| Gates | `worker/gates/admission.py` | seven admission gates; a candidate needs all of them |
| Publish | `worker/cli.py` | decide which specs ship, write the bundle, mark abstention bases and pairs |
| Score | `worker/eval/run.py` | sample, ask, grade, aggregate, apply the shipping gate |
| Providers | `worker/eval/providers.py` | endpoint catalogue, quota ledger, retry and pacing |
| Stats | `worker/eval/stats.py` | cluster bootstrap over scenes |
| Audit | `worker/audit.py` | blind sheet and key, two-judge grading, human ceiling |
| Identity | `worker/pack.py` | hash of generator sources + seed + specs + gate constants |

## The pipeline, stage by stage

<!-- generated:funnel -->

| Stage | In | Out | Note |
|---|---|---|---|
| specs | 480 | 480 | typed world spec per scene |
| candidates | 480 | 2,730 | questions compiled from each spec |
| admitted | 2,730 | 2,502 | yield 91.6% |
| renders | — | 1,643 | clean render plus one per variant scene |
| published images | 1,643 | 1,551 | one per published scene |

<!-- end:funnel -->

**1. Seed.** A run draws one integer (`--seed`). Every scene's seed is that integer
combined with its index, so the pack is reproducible from two arguments. Nothing is
sampled from a corpus, downloaded, or pasted in.

**2. Spec.** `worker/world/spec.py` builds a `DashboardSpec`: which panels exist, six bars
with labels, a 24-point line series with a log or linear axis and single-sample spikes, a
gauge with value bands, lamp states, an optional threshold line, a unit, an axis range.
Constraints are enforced at construction — peaks are separated so the peak marker is never
half-covered, and a "below" seed keeps the peak under 60% of the ceiling so a limit line
can sit above it and the question "is the peak above the limit?" still has both answers in
the pack.

**3. Compile.** `worker/tasks/compile.py` writes the question text from the spec and the
answer from the same numbers: `bar_read` (nearest 5, tolerance ±3), `bar_rank`, `line_peak`
(nearest 5, tolerance from the axis), `series_higher_peak`, `gauge_zone`, `light_count`,
`alarm_count`, `threshold` (above/below the limit), the compositional reads
`bar_above_peak`, `gauge_gated_rank` and `alarm_gated_lights`, and `abstain` (the evidence
is absent). Compositional items also carry a typed program, which is what lets `/tasks` show
*constructed vs oracle* side by side.

**4. Render.** `worker/render/scene.py` draws with Pillow and returns both the PNG bytes
and a manifest of pixel rectangles: every bar's top, the needle polygon, the tick pixel
positions, the label boxes. That manifest is what makes the pixel oracle possible — it is
geometry, not a copy of the answer.

**5. Verify.** Four independent checks run on the render:
- **oracle** (`oracles.py`) — reads bars, needle and ticks out of the PNG's pixels and
  answers the question from those pixels alone;
- **tier A** (`tiera.py`) — a second implementation of the same read, written separately,
  so a bug in one shows up as a disagreement instead of a wrong label;
- **fault injection** (`inject.py`) — mutate the spec (move the bar, cross a zone edge,
  flip a lamp) and require the oracle's answer to change in the expected direction;
- **dedupe** (`dedupe.py`) — dHash identity so two "different" scenes cannot be the same
  picture.

**6. Gate.** `worker/gates/admission.py` admits an item only when all seven gates pass. A
scene that fails is dropped whole — items never ship from a half-broken picture.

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

**7. Publish.** `worker/cli.py` decides which specs ship (never a rejected one), publishes
one image per scene, marks abstention bases and their restored twins, and derives
`run.pairs` from the surviving pair list so pairing metadata describes the bundle rather
than the generator's intent.

**8. Score.** `worker/eval/run.py` samples items stratified across archetypes, asks the
model, grades the answers, and writes the record back into the bundle.

**9. Package.** `scripts/package.py` builds `dist/meter-1.tar.gz` and refuses to build when
the case list does not match the pack case for case. `--check` builds twice and compares
manifests.

## The pack as shipped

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

The pack id is a hash of the generator sources, the seed, the spec count and the gate
constants (`worker/pack.py`). `tests/test_pack_and_stats.py` asserts that the committed
bundle still matches the current sources, so a score stays traceable to the code that made
the pixels: edit the generator, and the suite fails until you rebuild.

### Item mix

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

## How variation is produced

Variation is a declared table, not a hash and not a second picture next to a clean one.
`worker/mix.py` holds `SCENE_SLOTS` and `VARIANT_MIX` as shares of 100 published scenes,
and walks them with a per-decision step that is coprime with 100, so each axis lands within
a few scenes of its declared share on every build.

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

| Axis | What the renderer changes | What the model must do instead |
|---|---|---|
| `field-conditions` → glare | a bright gradient wash over a panel corner | ignore the wash, keep the geometry |
| `field-conditions` → downscale | the panel re-rendered at 55% and placed back | read the same values at lower effective resolution |
| `field-conditions` → occlude | a rectangle covering part of a panel | answer from what is still visible, or abstain |
| `field-conditions` → jpeg | JPEG round-trip at low quality | tolerate block artefacts on thin lines |
| `annotation-off` | numeric labels on bars, points and the needle suppressed | read geometry and axis, not printed text |
| `layout-shift` | panels swapped to the mirrored slot | re-locate the same panel before reading |
| `axis-shift` | axis range or log/linear changed on the same value | interpret the axis, not the bar height |

`annotation-off` is the axis that isolates OCR from perception: every other variant leaves
the printed number available, so a model can pass by reading text. With the numbers gone,
only the geometry, the ticks and the axis labels remain.

The answer does not change when the *render* changes: a glare, occlusion, downscale or JPEG
scene asks exactly the questions its clean render asks, so a difference between the two is
the model's, not the pack's. When the *spec* changes (layout-shift, axis-shift) the
questions are compiled fresh from the moved spec.

Why a declared table rather than a hash: a hash mod 100 over one build put the variant
share at 23.5% against a table that said 30, and per-archetype counts spread from 74 to
208 against a declared 104. The table plus a stratified walk puts each axis within a few
items of its share on every build.

Why one image per scene rather than "clean plus degraded": the paired design spent two
images on one dashboard and diluted the variant slice to 13.1% of items against a 30%
target, and "scene" stopped meaning "one picture a model looked at". Whole-scene variants
make the share of scenes the share of items, and halve the images a variant dashboard
costs.

## How an answer is generated and proven

An answer in METER has four independent witnesses. An item ships when they agree; the
bundle records which ones ran.

| Layer | Question it answers | Where |
|---|---|---|
| Constructive | what did the spec say? | `worker/tasks/compile.py` |
| Pixel oracle | what do the pixels say? | `worker/verify/oracles.py` |
| Tier A | does a second implementation of the read agree? | `worker/verify/tiera.py` |
| Fault injection | does the answer move when the world moves? | `worker/verify/inject.py` |

- **Constructive answer.** Derived from the same floats the renderer used, so it cannot
  drift from the picture. The item carries the tolerance it is graded with and, for
  compositional items, the typed program that produced it.
- **Pixel oracle.** Reads the PNG, not the spec: it finds the bar top against the tick
  geometry, the needle angle against the arc, the limit line against the plotted peak.
- **Tier A.** A second, separately written read of the same pixels. Where the two disagree,
  the item does not ship; where the render is unreadable, that is counted apart from a
  disagreement so "the pack is wrong" and "the picture is unreadable" never share a cell.
- **Fault injection.** Each injected fault names a change and the direction the answer must
  move. An injection that does not move the answer is a broken question, and it fails the
  build.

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

- **Twin pairs.** For most scenes a second item asks the same question with one minimal
  edit (a boundary twin crossing a zone edge by under one unit, a value twin at the same
  label). Twins in the same scene are by design; a *cross-scene* dHash match is a
  duplicate and the later scene is dropped whole. Pairing metadata is published only for
  tasks whose partner also survived admission, and `run.pairs` is derived from that list.
- **Human audit.** A run-08 sample of 30 items, one per archetype, went to two judges who
  answered from the image alone and did not compare notes. The sheet is
  `public/data/audit/audit-sheet.csv`, the key stays at `data/audit/audit-key.json` outside
  the web root, and `python3 -m worker.cli audit-grade --sheet <completed.csv>` scores a
  filled sheet. The result is recorded in `run.audit.grade` — aggregate, causes and per-item
  verdicts, never an answer — and shown at `/audit`.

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

The audit is worth more for what it found than for its headline:

| Finding | What it means | What changed |
|---|---|---|
| Three misses answered a question the image cannot answer — "no alarms" for a dashboard whose alarm panel is gone | The judges were never told the abstention convention; the sheet said "answer from the image only" and stopped there | The sheet, the served JSON and `/audit` now carry the convention: if the panel or value a question needs is not drawn, the answer is `undetermined` |
| Two misses wrote the pump letter — `B` for `PUMP-B` | The grader demanded the full label from a reader who had found the right bar | `grade()` accepts a bare letter when no other pump carries it; measured on the stored answers, the model's recorded score does not move |
| One item was drawn whose own Tier-A cross-check says *unreadable*, and neither judge could find the series the question names | The pack ships definite answers for items it cannot itself read back (the unreadable count in the verification table) | Recorded as `contested` in `run.audit.grade` and named on `/audit`. Demoting those items to abstention is a gate change and needs a rebuild; it is the next change, not a footnote |

An audit key older than the pack used to grade a finished sheet to nothing and report a
null ceiling, which reads like a completed audit. `audit_ceiling` now refuses a key that
does not seal every row and names the rebuild.

- **Sealed arm.** The sealed 267 items live in `worker/holdout/`, are never in git or in the
  distributable, and are scored with `--sealed`. Sealed results are recorded under
  `run.eval.sealed` and never touch the public headline or the gate.

## How a model's multimodal capability is measured

One prompt version (`v4`) for every arm, so a score is comparable across models; the
bundle refuses to mix prompt versions silently.

| Step | Rule | Why |
|---|---|---|
| Sample | stratified across archetypes, `--sample N` per archetype | a random draw starves the rare archetypes |
| Arm | `image` (the PNG is sent) or `text-only` (only the question, no PNG) | the gap between the two is what "multimodal" buys |
| Answer format | one `{"answer": ...}` object, no prose | an unformatted reply is a parse failure, not a visual error |
| Grading | numbers within tolerance, labels exact (case and spacing normalised), `undetermined` only where the image does not say | the tolerance a human reader could hold |
| Twins | counted in the paired panel, excluded from the headline | otherwise accuracy depends on how many twins were sampled |
| Abstention | scored as a **unit** of two items: the missing-evidence item and its restored twin | refusal alone is cheap; refusal *and* the answer on the restored twin is the skill |
| Interval | cluster bootstrap over scenes, 2,000 resamples | items from one dashboard are not independent draws |
| Failures | parse, transport and wrong answer are separate fields | a timeout is not evidence about vision |
| Gate | image accuracy ≥ 0.70 **and** text-only ≤ 0.20 | a saturated pack and an OCR-shortcut pack both fail |

A model is measured on the endpoint named in its record — one provider and server per arm
— and the record carries `base_url`, prompt version, samples and temperature, so two rows
are never silently comparable when they are not.

### Abstention is a unit, not an item

Four conditions make the image insufficient: the panel absent, the value outside the axis,
the label hidden under another panel, the needle exactly on a zone boundary. Each
abstention item has a restored twin where the evidence is present. Scoring reads the pair:

| Pair outcome | Reading |
|---|---|
| both correct (refused the blind one, answered the restored one) | the model knows what it can see |
| answered blind, restored correct | guessing with a confident voice |
| refused both | refusal as a default, not as evidence |
| both wrong | it did not read either image |

The quadrant ships per condition, and a false answer is weighted as the failure it is.

### The shipping gate

`worker/eval/run.py:shipping_gate` blocks a run unless image accuracy is at least 0.70 and
the text-only baseline is at most 0.20. The constants are calibrated on a gemma run that
measured 0.774 against a 0.028 control, and they are pinned by a unit test including the
boundary. A blocked run is a valid run: the numbers are published with `passed: false` and
the reasons in `blocked_by`, because a pack with headroom is more useful to a lab than a
pack that reports "may ship" when nobody has read it.

Saturation is tracked, not hidden: any per-capability cell with at least 20 items and
accuracy at or above 0.95 is flagged as saturated, and every cell ships with its own
interval.

## The current measurement

<!-- generated:measurement -->

| Model | Arm | Prompt | Items | Scenes | Correct | Accuracy | 95% CI | Median ms |
|---|---|---|---|---|---|---|---|---|
| `gemini-3.1-flash-lite` | image | v4 | 83 | 69 | 61/83 | 73.5% | 64.2%–82.1% | 1,396 |
| `gemini-3.1-flash-lite` | text-only | v4 | 83 | 69 | 9/83 | 10.8% | 4.9%–18.2% | 637 |

Shipping gate (image ≥ 70.0%, text-only ≤ 20.0%): **passed**.

<!-- end:measurement -->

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

<!-- generated:splits -->

| Split | Items | Image accuracy | 95% CI |
|---|---|---|---|
| annotation-off | 8 | 62.5% | 33.3%–87.5% |
| axis-shift | 11 | 72.7% | 55.6%–88.9% |
| field-conditions | 8 | 75.0% | 33.3%–100.0% |
| in-distribution | 56 | 75.0% | 63.2%–85.7% |

<!-- end:splits -->

<!-- generated:pairs -->

| Pair measure | Value |
|---|---|
| Twin pairs in the scored sample | 9 |
| Pairs where both halves were answered correctly | 5 |
| Pairs that flipped on the edit | 7 (77.8%) |
| Flip-rate 95% CI | 44.4%–100.0% |
| Pairs with the identical answer on both halves | 2 |

<!-- end:pairs -->

<!-- generated:abstain -->

| Condition | Units | Both correct | Answered blind | Refused both | Both wrong | Unit accuracy |
|---|---|---|---|---|---|---|
| blank | 6 | 5 | 0 | 1 | 0 | 83.3% |
| contradiction | 1 | 0 | 1 | 0 | 0 | 0.0% |
| field_absent | 1 | 0 | 0 | 0 | 1 | 0.0% |
| occluded | 1 | 0 | 1 | 0 | 0 | 0.0% |
| **all units** | 9 | 5 | 2 | 1 | 1 | 55.6% |

<!-- end:abstain -->

Read the items count before the percentage. A 95% interval on 83 items is about ±9 points,
which is why the headline is published with its interval and not as a single number.

## Decisions and why

Each of these cost something and bought something; a reviewer should be able to argue with
the reason, not just the number.

1. **The tolerance is never finer than 1.5 px of axis (floor 4.0 units).**
   `worker/tasks/compile.py:99` computes the value of one axis pixel; a log axis compresses
   the whole range into ~260 px. Grading finer than ~1.5 px would measure anti-aliasing
   rather than reading skill, so the tolerance is `max(4.0, 1.5 × value-per-pixel)` and bar
   questions are asked to the nearest 5 with ±3. The same reasoning is why the generator is
   not split into ever-finer value bins: a 1-unit bin would multiply the question space
   while measuring the renderer's noise.
2. **One image per scene, variants are the scene's render.** A clean picture plus a degraded
   copy spent two images on one dashboard and cut the variant slice to 13.1% of items; the
   share of scenes now equals the share of items.
3. **The mix is a declared table, assigned by a stratified walk.** Hash assignment missed
   the declared share by 6.5 points and spread archetypes ±50%.
4. **Twins are excluded from the headline and measured as a flip rate.** Counting both
   halves made accuracy depend on twin sampling.
5. **Abstention is scored as a unit of two, not as an item.** A refusal rate alone rewards a
   model that refuses everything.
6. **Parse and transport failures are not wrong answers.** A prose reply or a timeout is
   not evidence about vision; mixing them in hides both an unformatted model and a flaky
   endpoint. Provider-side 5xx and rate limits are retried first.
7. **The pack id hashes the generator, so edit-then-no-rebuild fails the suite.** A score
   must be traceable to the code that made the pixels.
8. **Pairing metadata describes the shipped bundle, not the generator.** Publishing intent
   produced "unpaired" for 27 abstention items that had twins and "paired" for 23 bases
   whose twin was rejected.
9. **The gate constants are pinned and a blocked run is published as blocked.** Lowering the
   floor to make a run pass would remove the only number that says the pack is hard.
10. **One endpoint per arm.** A mixed-provider average is not a measurement of a model.
11. **The image path in the bundle is the file on disk.** The first Groq arm measured
    text-only at 0.247 while labelled `image` because `/runs/...` was resolved as an
    absolute path and the image silently did not load. Now only a real file counts.
12. **The case list is generated from the bundle.** `scripts/export_eval.py` writes
    `evals/meter-eval.jsonl`; `scripts/package.py` refuses to ship when the two disagree.

## Commands

| Command | What it does |
|---|---|
| `python3 -m worker.cli build --specs N --seed S` | build a pack: specs → renders → gates → bundle + images |
| `python3 -m worker.cli audit-grade --sheet CSV` | score a completed human audit sheet against the hidden key |
| `python3 -m worker.eval.run --provider X --model Y` | score a model on the public pack |
| `python3 -m worker.eval.run --sealed` | score the sealed holdout, recorded apart |
| `python3 -m worker.eval.run --dry-run` | print the plan and the quota it needs, call nothing |
| `python3 -m worker.eval.run --predictions FILE` | grade a file of answers, no network |
| `python3 -m worker.export --bundle DIR --out DIR` | write a build as `items.jsonl` + manifest + card |
| `python3 -m worker.grade --predictions FILE` | score a file of answers against a pack |
| `make factory RUN=<id> SPECS=<n> SEED=<s>` | draw a pack and export it as a dataset |
| `python3 scripts/export_eval.py` | regenerate `evals/meter-eval.jsonl` from the bundle |
| `python3 scripts/package.py` | build `dist/meter-1.tar.gz` and `dist/manifest.json` |
| `python3 scripts/package.py --check` | build twice, assert the manifests agree |
| `python3 scripts/docs_numbers.py --check` | fail if any number in the docs drifted from the bundle |
| `make bench MODEL=<id> [PROVIDER=groq]` | the one command a lab runs |
| `make grade PREDICTIONS=<file>` | score a lab's own answers file against a pack |
| `make test` | `pytest` |

Full flag reference: [`docs/reference/cli.md`](docs/reference/cli.md).

## Configuration

| Variable | Used by | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | `worker/eval/providers.py` | Gemini endpoint |
| `GROQ_API_KEY` | `worker/eval/providers.py` | Groq endpoint |
| `OPENAI_API_KEY` | `worker/eval/providers.py` | OpenAI endpoint |
| `ANTHROPIC_API_KEY` | `worker/eval/providers.py` | Anthropic endpoint |
| `OPENROUTER_API_KEY` | `worker/eval/providers.py` | OpenRouter endpoint |
| `TOGETHER_API_KEY` | `worker/eval/providers.py` | Together endpoint |

`vllm` and `ollama` need no key; they are reached through `--base-url`.

Keys are read from the environment only; nothing is written to the bundle or the cache.
Quota is tracked per endpoint in `worker/.cache/eval/ledger.json` (git-ignored), so a run
that hits a rate limit waits for the reset the provider named instead of retrying blindly,
and `--rpm`, `--rpd`, `--tpm`, `--max-calls`, `--max-usd` bound what a run may spend.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `pytest` fails on `test_pack_and_stats` after editing `worker/` | the bundle no longer matches the generator hash | rebuild: `python3 -m worker.cli build --specs 480 --seed 8` |
| `docs numbers: stale tables` | a table in README or `docs/` is older than the bundle | `python3 scripts/docs_numbers.py --write` |
| An arm reports `text-only` accuracy on an `image` arm | the image path did not resolve to a file | check `run.fit`/the record's `base_url`; all 2,502 paths must exist under `public/runs/` |
| A run stops early with `blocked_by: ["quota"]` | the endpoint's daily cap | `--resume` the same pack and endpoint after the reset |
| `package.py` refuses to build | `evals/meter-eval.jsonl` and the bundle disagree | `python3 scripts/export_eval.py` |
| `/tasks` shows a task with no image | the bundle points at a path outside `public/` | rebuild; the packaging test lists every missing path |
| `tsc --noEmit` fails after editing the console | a type in `lib/types.ts` no longer matches the bundle | update the type, not the bundle |

## Limits — what METER does not claim

- It measures **dashboards**, not charts in general: control-room panels, six bars, one
  line series, one gauge, lamps and a limit line.
- The public headline is a **sample**, not all 2,502 items; every number ships with its
  interval and its item count.
- Abstention covers **four conditions**. A model that fails some other way of being
  unanswerable is not credited for it.
- The sealed arm is small enough to be a check, not a benchmark of its own.
- Cost and latency are recorded per call, but the pack does not rank models on them.

## Documentation

| Page | Type | Read it for |
|---|---|---|
| [`docs/README.md`](docs/README.md) | index | the map and the conventions |
| [`docs/explanation/architecture.md`](docs/explanation/architecture.md) | explanation | how the modules fit, and why the boundaries are where they are |
| [`docs/explanation/variation.md`](docs/explanation/variation.md) | explanation | the variation engine, axis by axis |
| [`docs/explanation/answers-and-gates.md`](docs/explanation/answers-and-gates.md) | explanation | how an answer is proven before it ships |
| [`docs/explanation/measurement.md`](docs/explanation/measurement.md) | explanation | what a score means, and what it deliberately excludes |
| [`docs/explanation/decisions.md`](docs/explanation/decisions.md) | explanation | every decision with its cost and its reason |
| [`docs/how-to/build-a-pack.md`](docs/how-to/build-a-pack.md) | how-to | build, verify and publish a pack |
| [`docs/how-to/score-your-model.md`](docs/how-to/score-your-model.md) | how-to | score an endpoint inside a quota |
| [`docs/how-to/factory.md`](docs/how-to/factory.md) | how-to | draw a pack, export it, grade a predictions file |
| [`docs/how-to/audit-the-pack.md`](docs/how-to/audit-the-pack.md) | how-to | run the human audit and grade it |
| [`docs/how-to/package-and-ship.md`](docs/how-to/package-and-ship.md) | how-to | build the distributable a lab downloads |
| [`docs/reference/cli.md`](docs/reference/cli.md) | reference | every flag, generated from `--help` |
| [`docs/reference/bundle.md`](docs/reference/bundle.md) | reference | the bundle's fields and their meaning |
| [`docs/reference/numbers.md`](docs/reference/numbers.md) | reference | every number, generated from the bundle |
| [`DATASET_CARD.md`](DATASET_CARD.md) | card | provenance, licence, intended use |

## Licence and citation

Code under the repository licence ([`LICENSE`](LICENSE)); the pack and its images are
described in [`DATASET_CARD.md`](DATASET_CARD.md). Cite with [`CITATION.cff`](CITATION.cff).
