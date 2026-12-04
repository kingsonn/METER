# METER — the full assessment

**Multimodal Evaluation of Telemetry, Evidence and References**

A deep read of what was built, what was not, what the numbers mean, and what each number would
have to be to count as good by industry standards.

Companion to `README.md`. Everything numeric below is read from the shipped artefacts of
`run-07` (`public/data/run.json`, `worker/.cache/eval/`), not from memory of the build.

---

## 0. What is verified here, and what is not

| Claim | Status |
|---|---|
| Bundle contents, gate results, fault results, facet counts | Read from `public/data/run.json` this session |
| Model scores, CIs, per-capability splits, confusion patterns | Read from `public/data/run.json` + `worker/.cache/eval/*.json` |
| Text-only baseline 2.8% | Recomputed from 214 cached text-only responses (6 correct) |
| Industry anchors for CharXiv / MathVista / MMMU | Fetched from the benchmark repos' own READMEs today |
| ChartQA / CLEVR / VQA-v2 figures | **From working knowledge, not re-verified today** — the research service was down and arxiv/visualqa are not reachable from this workspace. Treat as approximate. |
| Anything about OpenAI/Anthropic internal evals | Inference from published practice, labelled as such |

Two facts frame everything else:

1. **One model ran.** Gemma 4 26B A4B, image mode. Not a frontier model, not two models.
   `limits` in `run.json` records why: Groq's catalog here serves no vision model, the connected
   Anthropic app accepts free text only, Gemini 3.1 Pro returned HTTP 429 at setup.
2. **The set grew; the model numbers did not follow it.** `run-08` ships 1,971 items (240 specs,
   854 pairs), but the only model scores in the repo are still the `run-07` ones (212 scored of 215).
   Every model number below is therefore a `run-07` measurement on a superseded bundle, and any
   dashboard count that says 1,971 is describing the factory, not an evaluation.

---

## 1. What METER is

A generator of synthetic control-room dashboards, a compiler that turns each dashboard into
visual questions, and a verifier that re-derives every answer from the rendered pixels before the
item is allowed to ship.

The claim it makes is narrow and testable: *for every shipped item, you can point at the pixels
that answer it, and you can prove that a model reading only the question text cannot answer it.*

That is the whole thesis. It is not "a new VQA benchmark" — it is "a benchmark whose ground truth
carries a receipt".

Scale of the codebase: **4,630 lines of Python across 20 files** in `worker/` and `tests/`, plus **1,854
lines** of TypeScript/TSX for the site.

---

## 2. The pipeline, stage by stage

### 2.1 World spec — `worker/world/spec.py` (218 lines)

A seeded `DashboardSpec` (pydantic) fully determines a dashboard: four bars with axis type
(linear, with a 1-in-3 chance of log), one gauge with a value drawn zone-aware
(nominal / warning / critical bands from `nominal_max` and `warning_max`), a line series with a
threshold, six lamps forced away from all-on and all-off, and an alarm table of severity rows.

No drawing code lives here. The spec is the *constructive* ground truth: answers are computed from
this object before any pixels exist. That separation is what makes dual provenance possible later.

**Facets it generates:** 5 panels (`bars`, `gauge`, `line`, `lights`, `alarms`), 2 axis types,
3 gauge zones, 6 lamps, N alarm rows.

### 2.2 Renderer — `worker/render/scene.py` (443 lines)

Pillow, 1280×760 panels. Every drawn element is registered with its bounding box, its colour, and
its occlusion status, producing a **calibration manifest** per image. Colour is mandated with
contrast floors (`MIN_CONTRAST = 3.0`, primary text `4.5` — the WCAG AA number).

This manifest is what the oracles and the legibility gate consume.

### 2.3 Question compiler — `worker/tasks/compile.py` (270 lines)

Eight archetypes, each a hand-written function that emits one or more tasks with a declared
answer type and tolerance:

| Archetype | Answer type | Tolerance | Items |
|---|---|---|---|
| `bar_read` | number | ±3.0 units | 84 |
| `gauge_zone` | label (3-way) | exact | 42 |
| `light_count` | number | exact | 27 |
| `alarm_count` | number | exact | 16 |
| `line_peak` | number | ±4.0–7.3, derived from axis pixel pitch | 15 |
| `threshold` | label | exact | 14 |
| `bar_rank` | label | exact | 11 |
| `abstain` | `undetermined` | exact | 6 |
| | | **total** | **215** |

Each spec also emits a **twin**: the same dashboard with one element altered, so the true answer
changes. 42 bar twins + 6 abstain twins = **48 pairs**.

Note: this is a template library (one Python function per archetype), not a compositional grammar.
That distinction matters in §4.

One detail worth crediting: the line tolerance is not a magic constant. `line_tolerance()` in
`worker/tasks/compile.py:79` computes the finest tolerance the rendered axis can honestly support
(≥ 4.0 units, or 1.5 px of axis pitch, with the log-axis formula accounting for compression). That
is the difference between grading reading skill and grading anti-aliasing — and it is the kind of
thing most benchmarks get wrong.

### 2.4 Pixel oracles — `worker/verify/oracles.py` (220 lines)

Seven oracles re-derive answers from the raster with numpy: bar extent against axis calibration,
needle angle against the dial ring, lamp luminance patches, chip colour against the severity
legend, series peak against the plot box, threshold crossing, and absence detection.

They receive the raster **and the calibration manifest** — never the world spec. That is a real
independence claim, but a bounded one: *the answer is visible given the drawing coordinates*. It
is not yet *a stranger with no metadata could recover this*. See §4.4.

### 2.5 Admission gates — `worker/gates/admission.py` (197 lines)

Six gates are defined; five run during admission, the sixth is advisory after eval.

| Gate | Name | What it enforces | Result on run-07 |
|---|---|---|---|
| G1 | Legibility | glyphs ≥ 10 px, contrast ≥ 3.0 (4.5 primary), no element outside its panel | pass on all admitted |
| G2 | Evidence sufficiency | the target panel exists and the oracle did not raise `OracleError` | pass on all admitted |
| G3 | Dual provenance | constructive answer == pixel-oracle answer | **215/215 = 100%** |
| G4 | Discrimination | the twin's answer actually flips | pass on all 48 pairs |
| G5 | Answer balance | no single answer > 45% of a family | **7 rejects** |
| G6 | Text-only baseline | accuracy must stay near chance | advisory, measured after eval |

Yield: 222 candidates → **215 admitted = 96.8%**, 7 rejected, all at G5
(e.g. `answer '2' would exceed 45% of alarm_count`).

A seventh gate, **G7 — effective question** (reject when a pruned sub-expression yields the same
answer), is proposed in §4.8. It is not in the code today and is deliberately not counted above.

### 2.6 Fault-injection harness — `worker/verify/inject.py` (258 lines)

Six mutation kinds × 12 seeds = **72 mutations**, each applied to a known-correct render:

| Mutation | Detected | Clean agreement |
|---|---|---|
| `bar_shift` | 12/12 | 12/12 |
| `blank` | 12/12 | 12/12 |
| `chip` (severity colour) | 12/12 | 12/12 |
| `light` | 12/12 | 12/12 |
| `needle` (gauge angle) | 12/12 | 12/12 |
| `series` | 12/12 | 12/12 |
| **Total** | **72/72 = 100%** | **72/72 = 100%** |

Read this correctly: it proves the oracle *reads the right pixels*, because changing those pixels
changes its answer. It does **not** prove the oracle is robust to rendering variation, because the
mutation is applied to the same geometry the oracle is calibrated on. §4.4.

### 2.7 Eval runner — `worker/eval/run.py` (391 lines), `worker/eval/answers.py` (123 lines)

Two prompts over the same 215 items: `image` (PNG + question) and `text` (question only, no image).
Answers are parsed as JSON, compared with the declared tolerance, and every response is cached
under `worker/.cache/eval/` so a rerun is free. CIs are Wilson intervals. Pair statistics are
computed per model. Failures are stored with a human reason — *"gave a definite answer to an
unanswerable item"* — not just a wrong/right flag.

A run now ends with a shipping gate (`shipping_gate` in the bundle, exit code 1 when blocked):
image accuracy must be **≥ 0.70** and the text-only baseline **≤ 0.20**. The floors are calibrated
on the run-07 gemma run (0.774 / 0.028), not invented: the first says the vision model is doing
better than guessing on this set, the second says the questions are not answerable from wording
alone. Both are constants at the top of `run.py`; change them only with the run that justifies it.

### 2.8 The site — `app/`, `components/`, `lib/` (1,718 lines)

Four routes: `/` (overview), `/tasks` (browsable gallery with the base/twin PNG pair side by
side), `/report` (the eval report: accuracy, CIs, capability matrix, failure examples). `/diag`
was removed; the bundle it exposed is served at `/data/run.json`. Static bundle is 0.3 MB of JSON,
so the whole thing renders without a server round trip.

---

## 3. The build table, expanded

Legend for status: **Done** = shipped and evidenced in `run-07`. **Partial** = exists but does not
yet enforce what it claims. **Not started** = no code.

### 3.1 Done

| Item | What it actually is | Evidence | What is still thin |
|---|---|---|---|
| Spec → render → question pipeline | Seeded world spec, Pillow renderer with element registry, 8 archetype functions | 42 specs, 222 candidates, 215 admitted | Templates are hand-written per archetype; no grammar |
| Dual answers per item | Constructive answer from the spec, pixel answer from the PNG, compared at G3 | 215/215 agreement (100%) | Both paths share the renderer's calibration manifest — see §4.4 |
| Answer balance enforced (G5) | No answer string dominates a family above 45% | 7 rejects with named reasons | Only alarm_count trips it; other families never approach the cap |
| Twin discrimination (G4) | Each pair has a single-element edit that changes the truth | 48 pairs, 42 bar + 6 abstain | Twin pairs exist for only 2 of 8 archetypes |
| Fault-injection harness | 6 mutation classes × 14, with clean-control runs | 84/84 detected, 84/84 clean | Same-geometry mutations; no blur/glare/scale axis |
| Text-only exploitability measured | Same questions, no image | 6/214 = **2.8%** | Per-item G6 still cannot reject; the run-level gate now blocks shipping above 20% (§2.7) |
| Capability + difficulty facets | 7 capabilities, 3 difficulty bands, cross matrix | `facets`, `matrix` in `run.json` | Difficulty labels do not track measured difficulty — see §3.4 |
| Eval runner with caching + CIs | Wilson intervals, parse-failure accounting, per-pair stats | 215 attempts, 212 scored, 11 parse fail, 3 transport fail | One model, one sample, temperature 0 only |

### 3.2 Partial

Status note: this table describes `run-07` (215 items). The `run-08` build below replaced most of
these gaps — see §3.5 for the shipped-now list with its evidence.

| Item | Claim | Reality | Why it matters |
|---|---|---|---|
| Exploitability gate | "Items a text-only model can answer are rejected" | Text-only sits at 2.8%, but G6 runs *after* admission and cannot reject anything | The gate is an observation, not a filter. On a easier family it would pass items with language-prior shortcuts |
| Legibility gate | "Every shipped item is readable" | Checks font px and contrast against the manifest | Does not check that the *answer* is within the rendered viewport after occlusion; relies on the manifest being honest |
| Provenance | "Answer checked against the pixels, not the data" | Two sources compared | Both sources descend from the same render manifest, so agreement is partly structural (§4.4) |
| Capability coverage | Target was 10 capabilities | **7 shipped**: direct read, counting, zone classification, chart extraction, threshold judgement, comparison, abstention | *(Earlier reported as 5 of 10 — the shipped facet ledger is 7. Correcting that here.)* |
| Model coverage | Two models configured | 2 set up, **1 ran** (Gemma 4 26B A4B) | No frontier comparison, so no claim about "frontier models" is supported yet |
| Robustness axes | Planned degraded renders | Not present | Every image is clean, flat, unoccluded, 1280×760 |
| Layout / axis invariance split | Planned OOD variants | Not present | Every render uses one layout and one axis scale, so prior memorisation is untested (§4.2) |
| Compositional questions | Planned multi-panel queries | Not present — templates emit one clause each | **The reason four families are saturated** (§3.4); no IR to build a harder question from (§4.8) |
| Effective-question gate (G7) | Rejects items a pruned question also answers | Not present | Single-panel templates have nothing to prune, so it needs §4.8 first |
| Difficulty labelling | easy/medium/hard assigned by the compiler | Labels inverted vs measurement (§3.4) | Any difficulty-conditioned claim is currently noise |

### 3.3 Not started

| Item | Why it is on the list | Effort |
|---|---|---|
| Human audit of reference answers | Independently validates G3 with humans instead of the oracle | 200 items × 2 annotators, ~2 days |
| IRT / difficulty calibration | Replaces hand-assigned difficulty with measured difficulty | 1 day of code, needs ≥2k responses |
| Multi-sample eval (3 seeds/temps) | Separates knowledge from luck; gives variance | 3× API calls |
| Database (Drizzle/zod) | Items, runs, responses, verdicts as rows instead of one JSON file | 2–3 days |
| `/compare` route | Side-by-side model comparison in the UI | 1 day |
| `/generate` route | On-demand item generation from the browser | 1–2 days |
| Tests | **Zero test files in the repo.** No pytest, no vitest, no CI workflow | 2 days for meaningful coverage |
| CI | No `.github/workflows` | Half a day once tests exist |
| Private holdout | Nothing is held back, so contamination is unmeasurable | Needs a second seed space and a rule about who sees what |
| Compositional program IR | The only fix here that raises item difficulty rather than tightening its measurement | 3–5 days for the IR plus constructors (§4.8) |
| G7 effective-question gate | Catches items with a redundant clause | 1 day, after the IR |
| Layout / axis OOD split | Tests prior memorisation, not exact-image memorisation | 1 day; palette axis blocked on §4.4 |
| Twins for remaining 6 archetypes | G4 has only ever run on `bar_read` and `abstain` | A few lines per template, inside §4.1 |
| Auth / rate limits / deploy config | Site is read-only static; no user accounts | Only needed if this becomes a service |

### 3.4 Two numbers that contradict the design

**Difficulty is inverted.** Measured accuracy by the compiler's own difficulty label:

| Label | n | Accuracy | 95% CI |
|---|---|---|---|
| easy | 153 | 77.8% | 70.6–83.6 |
| medium | 45 | **68.9%** | 54.3–80.5 |
| hard | 17 | **82.4%** | 59.0–93.8 |

"Hard" scores higher than "medium". The cause is in the composition, not the model: the "hard"
bucket is 14 `threshold` items (model: 14/14) + 3 `chart extraction`; the "medium" bucket holds
`gauge_zone` (50%) and `abstention` (0%). So the label describes how the template was authored,
not how hard the item is. Any claim of the form "models struggle with hard items" is unsupported
by this bundle.

**Half the families are saturated.** `alarm_count` 16/16, `threshold` 14/14, `bar_rank` 11/11,
`bar_read` 76/84 (90.5%). Four of eight archetypes give no headroom. The informative families are
`gauge_zone` (50.0%), `line_peak` (26.7%) and `abstain` (0/6).

### 3.5 What `run-08` actually shipped (verified from `public/data/run.json`)

| Workstream | State in `run-08` | Evidence |
|---|---|---|
| Scale (§4.1) | 240 specs → 2,299 candidates → **1,971 admitted**, 0.857 yield | `run.specs/candidates/admitted/yield` |
| Twins for every archetype | **854 pairs**; a twin is emitted per item, edits recorded per pair | `run.pairs`, `pairs[].edit` |
| OOD splits (§4.2) | 1,893 in-distribution / 41 field-conditions / 32 layout-shift / 5 axis-shift | `facets.splits` |
| Program IR + compositional items (§4.8) | 531 depth-3 and 77 depth-2 items, each with `program` and `hops` | `tasks[].program`, `tasks[].hops` |
| G7 effective-question gate | live; rejected 5 candidates | `gates[].id == "G7"` |
| Tier-A oracle (§4.4) | 276 shipped items compared: **266 agree**, 10 differ, 1 unreadable — **14.0% coverage** | `run.tier_a` |
| Fault injection (§2.4) | **72/72 detected**, **72/72 clean**, all six mutation kinds at 1.0 | `run.fault` |
| Private holdout (§4.7) | 48 specs, 234 items after dropping 54 near-duplicates, written to `worker/holdout` and not published | `run.holdout` |
| Near-duplicate check | 2,994 render pairs at dhash ≤ 3; **0 are published base↔twin pairs**, so it is a report, not a gate | `run.duplicates` |
| Human audit (§4.5) | **still external**: sheet exported to `public/data/audit/`, nobody has judged it | `audit-sheet.csv` |

Two honest caveats on that table. The holdout is now **filtered**, not merely reported: the 54
renders within dHash distance 3 of a published image are dropped at build time, leaving 234 items and
an overlap of 0. That also removes the old compromise — the holdout still tests unseen *seeds*, and
it no longer tests unseen *visual* content, because every spec shares one panel layout. Tier-A is a
sample of seeds where `seed % 4 == 0` and covers 14.0% of the shipped set, which is why it is now
published as a coverage ratio beside the agreement count rather than as an absolute.

The fault gate caught two real defects while this was being built, both since fixed: the series
mutation clipped its peak into a flat plateau (making the apex marker invisible), and the two
series' peaks were allowed to coincide (making the topmost stroke unattributable). The spec now
keeps the queried peak 0.07 of the axis clear of the other series, the mutation never clips, and
the oracle refuses an apex whose marker disc is incomplete instead of reporting the visible
sub-pixel.

A third defect came out of the page check, not the gates: the pairing label lied in both
directions. The 27 abstention bases never had `pair_role` set (so the explorer called them
"unpaired" while their twin shipped), and 23 composite bases kept `pair_role = "base"` after their
twin was rejected at a gate (so the explorer called them "paired" with no partner anywhere). The
bundle now publishes `pair_role` only after the pair survives admission — `worker/cli.py`
reconciles records against the surviving pair list and takes `run.pairs` from that list, not from
a count of roles. Out-of-distribution clones are labelled `ood_clone` rather than `twin`, so a twin
label always has a record. Rebuilding the same seed now reproduces 1,973 admitted and 854 pairs in a
separate process, and every published "paired" item has a partner in the bundle.

---

## 4. The fix, in detail

Eight workstreams. For each: the defect, the change, the arithmetic that motivates it, effort, and
the definition of done. §4.1–4.7 fix how precisely the benchmark measures; §4.8 changes what it can
measure at all.

### 4.1 Scale to ~2,000 items

**Defect.** One accuracy number with a ±5.6 pp interval, and per-capability cells as small as n = 6.

**Change.** ~400 specs × ~5 tasks/spec. Keep families balanced so no capability falls below n = 200.

**Arithmetic.** Wilson half-width at p ≈ 0.8:

| n | Half-width |
|---|---|
| 212 (now) | ±5.4 pp |
| 800 | ±2.8 pp |
| 2,000 | ±1.8 pp |

For a per-capability claim you need the *per-family* n, not the total: `abstention` at n = 6 has a
CI of 0–39%. The fix is 200 abstain items, not 2,000 total.

**Also in this workstream — twins for every archetype.** Today 48 pairs cover 2 of 8 archetypes
(`bar_read`, `abstain`), so the two hardest slices, `gauge_zone` and `line_peak`, have no
counterfactual proof at all. G4 only ever ran on the family that was easy to perturb. Generating
pairs per archetype is a compiler change of a few lines per template and it is the highest
value-per-hour item in this document. Two pair kinds matter most:

- **Gauge boundary twins** — move the needle 1–2° across `warning_max` so the true zone flips by a
  single step with no other edit. This converts §6's downgrade finding from post-hoc observation
  (19 of 20 errors toward a safer zone) into a designed measurement of *directional error rate*.
- **Line-peak twins** — shift the peak by one gridline, the exact failure mode 6 of 15 items hit
  today. This separates "read the plot" from "rounded to a tick label".

**Effort.** Renderer scales trivially (about 0.2 s/image); the cost is eval calls and review time.

**Done when.** Every archetype has ≥ 30 twin pairs, gauge boundary twins exist, and the report
prints directional error rate per archetype.

### 4.2 Three image families, not one

**Defect.** One family (clean control-room dashboard) means a model can pass by learning one
layout. There is nothing to generalise *to*.

**Change.** Add (a) a second domain — P&ID / schematic with flow arrows and valve states, same
oracle discipline; (b) a degraded family — glare, JPEG artefacts, 0.5× downscale, partial
occlusion, deliberately at the G1 contrast floor.

**Why.** The delta between clean and degraded accuracy is the robustness number labs actually
read. Right now that delta is unmeasurable because there is no degraded condition.

Clean-vs-degraded *is* this workstream — a blurred render of the same `DashboardSpec` is the
degraded twin, and it should be reported as a paired delta rather than as a second family with its
own accuracy. Do not file it as separate work.

**Also in this workstream — a layout/axis OOD split.** A private holdout (§4.7) stops exact-image
memorisation but not *prior* memorisation: a model can learn that top-left is always bars, that red
always means critical, and that the axis is always linear. Add a split where, against a fixed set
of questions, the renderer varies:

| Axis | Variant | Safe today? |
|---|---|---|
| Panel position | shuffled, 2×3 vs 3×2 vs stacked | **Yes** — geometry is re-registered per render, oracles read the manifest |
| Axis scale | linear ↔ log, unit changes, reordered ticks | **Yes** — `line_tolerance()` already handles log compression |
| Palette / severity colours | inverted theme, non-red critical | **No** — blocked on §4.4 |

The palette column is the important one and it is a hard dependency, not a preference: today's
severity oracle reads chip colour *from the manifest*, so inverting the theme defeats the oracle
before it tests the model. Report the split as `in-distribution` vs `layout-shifted` vs
`axis-shifted`; palette-shift lands only after Tier A oracles exist.

**Done when.** Three families × ≥600 items, the clean→degraded delta is reported per capability
with CIs, and layout- and axis-shifted splits have their own accuracy columns.

### 4.3 Three samples per item

**Defect.** `limits` says it plainly: *"Scores are one response per task at temperature 0. No
repeated sampling, so no seed-variance estimate is reported."*

**Change.** 3 samples per item (temperature 0.6–0.8, or 3 seeds), report `pass@1`, `maj@3`, and
self-consistency rate.

**Why.** A single-sample score at T=0 cannot distinguish "knows it" from "guessed once". It also
means the 77.4% number has no error bar for model stochasticity on top of the sampling interval.

**Done when.** Every reported accuracy carries both a sampling CI and a sample-to-sample variance,
and the pair analysis reports flip rate at `maj@3` as well as `pass@1`.

### 4.4 Make the oracle genuinely independent

**Defect.** `worker/verify/oracles.py:1-7` states the oracle takes "the calibration manifest
(geometry and palette)". So the two "independent" sources are: answers computed from the spec, and
answers recomputed from pixels *using coordinates the renderer wrote down*. G3 at 215/215 and fault
detection at 84/84 are therefore partly guaranteed by construction: the oracle is told where the
bar is, so moving the bar's pixels necessarily moves its answer.

This is the single most important critique of the build. It does not make the results wrong — it
means the evidence supports a weaker sentence than the one the README implies.

**Change.** Two tiers:

- **Tier A (calibration-light):** oracle finds the panel by colour/edge search, recovers the axis
  from tick marks and labels, and locates elements without bbox hints. Only a coarse "which panel is
  this" hint survives.
- **Tier B (metadata-free):** fully self-locating, no manifest at all.

Then re-run G3 and the fault harness. Expect agreement to *drop* — that drop is the honest measure
of how much of today's 100% was structural. A gate that can fail is worth more than a gate that
passes.

**Done when.** Tier A agreement is reported separately from Tier B, and the fault harness includes
mutations the oracle was not calibrated for (rotate 2°, blur 1.5 px, shift palette).

### 4.5 Human audit

**Defect.** Every reference answer was validated by code that shares lineage with the renderer. No
human has checked whether a person agrees.

**Change.** 200 stratified items (25 per archetype), 2 annotators, blind to the reference answer.
Compute Cohen's κ and disagreement rate; resolve with a third annotator.

**Target with a reason.** Auto-generated ground truth for *verifiable* extraction should be at
≥ 98% human agreement, because the failure mode — a confidently wrong label — poisons every model
score downstream. κ ≥ 0.80 is the conventional "almost perfect" band (Landis–Koch); κ ≥ 0.90 is
what a benchmark people cite should show. Publish the 2% worst cases as the honest error bar.

**Done when.** κ, agreement rate, and a list of every disagreed item with the resolution are in
the dataset card.

### 4.6 IRT / difficulty calibration

**Defect.** Difficulty labels are inverted (§3.4).

**Change.** Fit a 2PL or Rasch model over ≥5 models × ≥1,000 items, then report item difficulty
and discrimination instead of `easy/medium/hard`. Until then, label nothing.

**Why it is worth the effort.** It tells you which items are *informative* (high discrimination)
versus which are noise, and it is the standard way to (a) prune saturated items and (b) price a
benchmark's effective length. Note the current bundle already shows what IRT would formalise:
`threshold` at 14/14 has near-zero discrimination, `gauge_zone` at 50% has high discrimination.

**Done when.** Each item carries `b` (difficulty) and `a` (discrimination), and the site ranks
items by information, not by hand-assigned band.

### 4.7 Private holdout + contamination control

**Defect.** Everything is public and seeded from a small seed space; anyone can regenerate it.

**Change.** Public dev set (2,000) + private holdout (500) generated from a seed range never
published, with the generator's public seed space documented and the holdout rotated yearly. Add a
near-duplicate detector (perceptual hash) so a model's training set can be checked against the
holdout.

**Why.** This is the difference between "a benchmark" and "a demo": the moment a lab can train on
your items, the scores stop meaning anything.

**Done when.** Holdout exists, hash index exists, and the dataset card states the policy.

### 4.8 Program IR: compositional questions + the effective-question gate

**Defect.** Nothing else in this list makes a question *harder*. §4.1 adds volume, §4.2 adds a
degraded condition, §4.6 prunes with IRT — none of them moves a saturated family off 100%. The
compiler is eight hand-written functions emitting one clause each (`worker/tasks/compile.py`), so
there is no representation a harder question could be built from.

**Change, part one — a small program IR.** Represent each question as a typed expression over panel
readers (`read_bar(i)`, `gauge_zone()`, `count_lit()`, `line_peak()`, …) plus operators
(`if`, `count_where`, `compare`, `sum`). Templates become constructors over that IR instead of
f-strings. Two panels, one question: *"If the gauge is in the critical zone, what is the peak of
the line series?"* or *"How many lit lamps correspond to bars exceeding the threshold?"*

**Change, part two — G7, effective question.** With an IR you can prune: strip a sub-expression,
re-derive the answer from the oracle, and reject the candidate if the shorter program yields the
same answer. That is the CLEVR "effective question" idea, and it catches the shortcut this pipeline
cannot see today — *"the value of the red bar taller than the blue one"* is a single read if only one
red bar exists.

**Sequencing, and why these are one workstream.** G7 is near-vacuous on today's templates: `bar_read`,
`threshold` and `gauge_zone` are single-hop, so there is nothing to prune. Build the IR and G7 costs
about twenty lines; build G7 alone and it rejects almost nothing. Same infrastructure, so same
workstream.

**The constraint that keeps it diagnostic.** A compositional item is a conjunction: accuracy
multiplies, so a two-hop item lands at 25–40% with no way to tell whether the model misread the dial
or the plot. That would destroy the one thing this bundle is good at (§7: the failure taxonomy).
So record per-hop correctness — gate read? dependent value read? — and report **hop accuracy beside
the joint number**. The publishable claim is the gap between them: *joint accuracy collapses while
hop accuracy holds* is evidence of a composition failure, not a perception failure. No public chart
benchmark reports this, which is what makes it worth building (§6, route 2).

**Effort.** IR plus ~10 compositional constructors: 3–5 days. G7: 1 day. Rerun of the oracle over
composites: free once §4.4 lands, since the oracle must re-derive *both* hops.

**Done when.** Every question serialises to the IR, ≥ 30% of items are two-hop, G7 runs as a real
gate with a reject count, and the report prints hop accuracy beside joint accuracy per archetype.

### 4.9 What the fix does *not* require

Not required: a database, auth, a `/generate` UI, Drizzle/zod, or CI with coverage gates. Those are
engineering hygiene (§8), separable from whether the measurement is trustworthy. If only three
things get done, do **4.4 (independent oracle), 4.5 (human audit), 4.1 (scale)** — in that order.
Everything else is presentation. If a fourth is possible, take **4.8** over the rest: it is the only
item that changes what the benchmark can measure rather than how precisely it measures it.

---

## 5. Compared to existing sets

The comparison that matters is per-dimension, not a single "better/worse".

| Dimension | METER (run-07) | CLEVR | ChartQA | CharXiv | MMMU | MathVista |
|---|---|---|---|---|---|---|
| Items | **215** | 700k questions / 100k images | ~32k (9.6k human) | 2,323 chart figures | 11.5k | 6,141 |
| Images | **96** | 100k renders | 22k charts | 2,323 real charts | 11.5k real | 5,141 |
| Source | Synthetic, seeded | Synthetic, seeded | Real charts, human+auto Q | Real arXiv charts | College exams | Real figures |
| Ground truth | Spec + pixel oracle, **1.000 agreement** | Programmatic (100% by construction) | Human-authored + templated | Human | Human expert | Human |
| Answer format | Numbers with tolerance, 3-way labels, abstain | Mostly 1-word | Numbers / short strings | Multiple choice + open | Multiple choice + open | Free form + choice |
| Text-only floor | **2.8%** | ~0 (not reported) | n/a | n/a | n/a | n/a |
| Reported human ceiling | none yet | ~92.6% (reported) | ~80.7% human (reported) | **80.5%** | high (expert) | **60.3%** |
| Reported model score | Gemma 4 26B: 77.4% | saturated ≈ 99% | SOTA ≈ 90%+ (reported) | GPT-4o **47.1%**, Claude 3.5 **60.2%**, GPT-4V **37.1%**, random 10.8% | GPT-4V **56%** at launch | GPT-4V **49.9%**, GPT-4o **63.8%** |
| Twin / invariance pairs | **48** | no | no | no | no | no |
| Per-item reject code | **yes** (G1–G6 with reasons) | no | no | no | no | no |
| Robustness conditions | **none** | limited | none | none | none | none |

Sources fetched today: [CharXiv](https://github.com/princeton-nlp/CharXiv),
[MathVista](https://github.com/lupantech/MathVista),
[MMMU](https://github.com/MMMU-Benchmark/MMMU). ChartQA and CLEVR rows are working knowledge.

**Reading the table honestly:**

- **Where METER wins:** provenance discipline. No other set in this table ships a per-item reason
  for why the answer is answerable, or a twin that proves the answer depends on the pixels, or a
  measured text-only floor. That is a real, if narrow, edge.
- **Where METER loses:** scale by three orders of magnitude, realism (every image is a clean
  synthetic render), human validation (zero humans), and model coverage (one non-frontier model).
- **Where it is genuinely in a different category:** FORMAT-style procedural sets assume "if the
  program computed it, it is true". METER assumes "if the pixels show it *and* the program computed
  it, it is true" — and pays for that with a gate pipeline. That is the contribution, and it is
  defensible.

**The uncomfortable comparison.** On the one axis METER is designed for — headroom — CharXiv and
MathVista are the standard, and METER is not there yet:

| Set | Best model | Human | Headroom |
|---|---|---|---|
| CharXiv (reasoning) | 47.1% (GPT-4o) | 80.5% | **33 pp** |
| MathVista | 49.9% (GPT-4V) → 63.8% (GPT-4o) | 60.3% | 0–11 pp |
| MMMU | 56% (GPT-4V) | expert | large |
| **METER** | **77.4%** (Gemma 26B) | none measured | **?** |

77.4% for a 26B open model is a warning, not a result: if a mid-tier model is at 77%, a frontier
model will be at 90%+, and the set is close to saturated before it has been shown to a frontier
lab. That, precisely, is what §4.1–4.4 fix.

---

## 6. Innovation audit

Claim by claim, with the honest verdict.

| # | Claim | Is it new? | Against what | Verdict |
|---|---|---|---|---|
| 1 | Synthetic dashboards as an image family | Partly | CLEVR (3D shapes), ChartQA (real charts), PlotQA, DVQA (synthetic bar/line charts), Chart-Synthetic. Dashboards with lamps + alarm tables are less covered than plain charts | **Incremental, defensible niche** |
| 2 | Answer verified from pixels, not just from the program | Yes, in the specific form | CLEVR accepts program truth; ChartQA accepts human truth. Deriving the answer from the raster and *comparing* is the dual-provenance idea | **Real contribution** — but weakened by shared calibration (§4.4) |
| 3 | Per-item reject codes (G1–G6 with reasons) | Yes, in this literature | Benchmarks publish aggregate filtering, not per-item reasons | **Genuine engineering novelty** |
| 4 | Twin pairs that prove answer-dependence | Partly | Counterfactual pairs exist in robustness work (e.g. VQA-CP, contrast sets) | **Real but not new**; contrast-set lineage |
| 5 | Measured text-only floor as a gate | Partly | Adversarial filtering (ADE) does this at scale | **Good instinct, weaker execution** (advisory gate) |
| 6 | Fault-injection as oracle validation | Yes, in this form | Mutation testing is old in software; applying it to *oracles* rather than to the *generator* is uncommon | **Nice, publishable as a method note** |
| 7 | Compositional question grammar | No | CLEVR is fully compositional; METER has 8 templates | **Behind the 2017 state of the art** — gap closed by §4.8 |

**Overall originality: 3 out of 5.** Not groundbreaking as a benchmark, genuinely interesting as a
*verification pipeline*. The strongest sentence you can honestly write is: *"we built a procedural
visual-QA generator whose ground truth is validated twice — from the world model and from the
raster — with per-item reject reasons and a measured text-only floor."* That is a methods
contribution, not a landmark dataset.

**What would make it a landmark** (pick one, not all):

1. **Proof that pixel-derived labels are cheaper and better than human labels at equal quality.**
   Run the audit (§4.5), show κ ≥ 0.90 at $0.02/item against human labelling at $0.40/item. That is
   a scalability claim labs care about and nobody has cleanly shown for dashboards.
2. **A capability that other benchmarks cannot isolate** — e.g. *severity downgrade under reading
   error*: the gauge confusion below is exactly this. Formalise it as a metric (directional error
   rate) that natural-image VQA cannot express. That is genuinely new.
3. **Robustness deltas as a first-class score** with a clean/degraded design, which no set in §5
   reports.

The gauge result is the seed of option 2 and is the most interesting number in the whole bundle:

| True zone | Model said nominal | warning | critical |
|---|---|---|---|
| nominal | 14 | 0 | 0 |
| warning | 8 | 4 | 1 |
| critical | 2 | **9** | 3 |

Of the 20 errors, **19 moved toward the safer zone** (critical→warning, warning→nominal,
critical→nominal) and exactly **1 moved toward the riskier one** (warning→critical). A symmetric
reading error and a systematic safety downgrade are very different failures in a control room, and
no natural-image benchmark can tell them apart. That is a research question, not a bug.

---

## 7. Would a frontier lab care?

Labs adopt an eval when it answers one of four questions: *is there headroom, is the signal
diagnostic, is it resistant to gaming, is it cheap and fast?* Score METER on the criteria they
actually apply.

| Criterion | What a lab wants | METER today | Verdict |
|---|---|---|---|
| Headroom | frontier ≤ 60–65% while human ≥ 80% | 77.4% from a 26B open model | **Fail** — near-saturated before a frontier model sees it |
| Diagnostic signal | per-capability spread that explains *why* | 26.7% → 100% spread, structured confusions | **Pass** — this is the strongest part |
| Statistical power | CI ≤ ±2 pp on headline, ≥200/capability | ±5.6 pp; abstention n = 6 | **Fail** |
| Contamination resistance | private holdout, or regenerate-per-release | nothing held back, seed space public | **Fail** |
| Robustness | clean/degraded pairs | none | **Fail** |
| Human reference | human ceiling measured | none | **Fail** |
| Coverage of a real job | maps to an operator task with consequences | yes: control-room reading, escalation | **Pass** — the framing is genuinely good |
| Cost & latency | minutes and cents per full run | 215 calls, 2,678 ms median, ~10 min serial, ~1.3 min at concurrency 8 | **Pass** |
| Reproducibility | one seed rebuilds everything | yes, `--seed 7 --specs 42` | **Pass** — better than most published sets |

**Verdict: not yet something OpenAI or Anthropic would showcase, and the reason is arithmetic, not
taste.** Five of nine criteria fail, and four of those five are the cheap ones. A lab will not put
a set on a launch slide if a 26B model already scores 77% and the interval is ±6 pp.

The version they *would* care about is specific: 2,000 items, three families including degraded
renders, 200 audited items at κ ≥ 0.90, private holdout, and a demonstrated spread where frontier
models land 55–65% with a human ceiling of 85%+. That is a 6–8 week build, most of it audit work,
and the gauge/abstention findings suggest the items to build it around already exist.

**What labs would genuinely like today**, even at this size: the failure taxonomy. "Refused never
(0/6), downgraded severity when wrong (19 of 20 errors), off by one gridline on a line peak (6 of
15) and returned prose instead of JSON on 4 more" is a more
useful sentence than another aggregate score. That is the thing to lead with.

---

## 8. CTO-level engineering audit

A CTO asks: can I run it, can I trust it, can I change it, can I staff it.

| Dimension | State | Grade |
|---|---|---|
| Reproducibility | Twin generation is seeded from a SHA-256 digest of the task id, so the same seed rebuilds the same bundle across processes; a two-process pytest check enforces it. Eval responses still cached by content key | **A** — deterministic, tested, self-describing |
| Type contract | Pydantic specs, typed `Task`, JSON bundle consumed by typed TS in `lib/types.ts` | **B+** — good at the boundary, no schema version field |
| Tests | 18 pytest checks over the bundle, the oracle boundary, the eval gate and determinism | **C+** — real invariants, no generator unit tests |
| CI | `.github/workflows/checks.yml`: pytest, `tsc --noEmit`, `next build` | **B** — gates the two commands that matter |
| Storage | One 0.3 MB JSON file, rewritten per run | **C** — fine at 2,000 items, cannot hold responses |
| Observability | Cache files + stdout logs + a `/diag` page | **C+** — no metrics, no trace ids, no cost accounting |
| Cost control | Not tracked. `median_latency_ms` only | **D** |
| Auth / multi-tenant | None, read-only static site | **n/a** for now |
| Deploy | Preview only; no container, no health check, no rollback | **C** |
| Docs | README and this document are checked against the code; archetype count, gate range and sampling are now stated correctly | **B+** |
| Licensing / dataset card | **None.** No LICENSE, no card, no citation block | **D** — a blocker for anyone reusing it |

**What a CTO would actually say.** "The architecture is right and the discipline is unusual — typed
specs, provenance per item, cached eval, reproducible seeds. But this is a notebook with a website:
the 18 tests and the CI workflow arrived yesterday and have never run on GitHub, there is no
database, no cost meter, one model and no licence. Give me two weeks of hygiene and it is a
service; leave it and it is a demo that will rot in a quarter."

The two-week hygiene list, ordered by risk:

1. **Schema version + dataset card + LICENSE.** Without these nobody can cite or reuse it.
2. **Tests on the three things that can silently lie:** oracle on golden PNGs, gate thresholds,
   tolerance comparison in `answers.py`. Target ~20 tests, not coverage theatre.
3. **CI:** `pytest` + `tsc --noEmit` + `next build` on every push. Half a day after (2).
4. **Move bundle + responses into Postgres** (Supabase is already connected). Items, runs,
   responses, verdicts. Keeps `run.json` as an export, not the source of truth.
5. **Cost and latency per run** in the report: tokens, calls, wall time, $.
6. **One command:** `make bench` = build + eval + report, so a rerun is not tribal knowledge.

None of this makes the *science* better. All of it decides whether the science survives contact
with a second engineer.

---

## 9. Numbers appendix — every figure, with an industry anchor

Rule used: an anchor is only "good" if it comes from a comparable measurement, not from a
different task. Where no honest anchor exists, that is stated.

### 9.1 Measurement quality

| Metric | METER | Denominator | Industry anchor | Verdict |
|---|---|---|---|---|
| Dual-provenance agreement (G3) | **100%** | 215/215 | Inter-annotator agreement on verifiable extraction: 95–98% typical, ≥ 99% expected for programmatic truth (CLEVR-style claims 100% by construction). κ ≥ 0.80 "almost perfect" | At the bar *for construction-based truth* — but it is self-agreement, not an audit (§4.4, §4.5) |
| Human audit | **none** | 0 items | A citable benchmark publishes κ and agreement; κ ≥ 0.90 is the citation-grade band | **Below bar** — the single biggest gap |
| Fault detection | **100%** | 84/84 | Mutation-killing score in software testing: 60–80% typical, > 90% strong, 100% usually means the mutants are too easy | At the number, **not** at the difficulty: same-geometry mutations |
| Clean-control agreement | **100%** | 84/84 | A mutation harness that also fails < 5% on clean controls is considered well-behaved | Good — no false alarms |
| Admission yield | **96.8%** | 215/222 | Generators with strict multi-gate admission typically keep 30–70%; > 95% suggests the gates are permissive | High yield is a **warning** here, not a win: only G5 ever rejects |
| Reject reasons per item | **yes** | 7 rejections, all G5 | Benchmarks usually publish aggregate counts only | **Above bar** |
| Text-only floor | **2.8%** | 6/214 | Random guessing on CharXiv-style open items ≈ 10.8%; language-prior exploitability that reviewers flag is ≥ 25–30% (VQA-v1 era); ≤ 5% is considered clean | **Good** — below chance, so no surface shortcut |
| Twin flip rate | **85.4%** | 41/48 pairs (7 pairs had a parse-failed arm) | Contrast sets report 70–90% of pairs actually changing model behaviour; invariance > 20% means the edit did not bite | **Good** |
| Twin both-correct | **72.9%** | 35/48 | For a well-designed pair set, both-correct should be high *if* the capability is present | Adequate; interpret with flip rate |
| Parse failures | **5.1%** | 11/215 | Structured-output (JSON mode / schema-constrained) should be < 1%; ≥ 5% points at an unconstrained prompt | **Below bar** — the prompt asks for JSON in text, not via schema |
| Transport failures | **1.4%** | 3/215 | Retried-then-failed rate ≤ 1% is normal on hosted APIs | At bar |

### 9.2 Model scores

| Metric | METER | Denominator | Anchor | Verdict |
|---|---|---|---|---|
| Overall accuracy | **77.4%** | 164/212 | CharXiv: GPT-4o 47.1 / Claude 3.5 60.2 / human 80.5. MathVista: GPT-4V 49.9 / GPT-4o 63.8 / human 60.3. MMMU: GPT-4V 56 | **Too high for a frontier-diagnostic set** — a 26B model is 17 pp under the CharXiv human ceiling |
| 95% CI | **71.3–82.5** | n = 212 | Benchmarks quote ±1–2 pp at n ≥ 2,000 | **Below bar** by ~3× |
| Direct read | **90.5%** | 76/84 | Saturated at ≥ 90% | Near-saturated |
| Counting | **88.4%** | 38/43 | CLEVR counting is saturated; robust counting under occlusion is the open problem (models drop 20–40 pp there) | Easy at this size; near-misses are ±1 (3→4 ×4, 4→5 ×1) |
| Zone classification (3-way) | **50.0%** | 21/42 | Chance 33.3%; a capable model should be ≥ 90% on a 3-band dial | **Below bar** — the headline weakness |
| Chart extraction (line peak, ±4–7 units) | **26.7%** | 4/15 | ChartQA SOTA ≈ 90% on numeric answers (reported, not re-verified); plots read by frontier models typically 60–80% | **Far below bar**; 6 misses are one gridline off (±5 to ±25), 4 emitted prose instead of JSON, 1 no response |
| Threshold judgement | **100%** | 14/14 | ≥ 95% is saturated | Saturated — drop or harden |
| Comparison (rank) | **100%** | 11/11 | ≥ 95% is saturated | Saturated |
| Abstention | **0%** | 0/6 | Good refusal behaviour on clearly unanswerable items: 60–90% for frontier models; 0% is a known failure mode | **Below bar, and the most publishable number in the set** |
| Median latency | **2,678 ms** | 212 calls | Interactive ≤ 1–2 s; batch eval 1–3 s | At bar for batch |
| Cost per full run | not tracked | 215 calls | — | Unmeasurable today |
| Difficulty monotonicity | **inverted** | easy 77.8 / medium 68.9 / hard 82.4 | Monotone decreasing is the design expectation | **Broken** — labels are authoring metadata, not difficulty |

### 9.3 The one metric with no industry equivalent

**Directional error rate.** 19 of 20 gauge errors moved toward a safer zone. No public benchmark
reports directional error because natural-image VQA has no ordering on its answers. If METER
reported `downgrade rate` and `upgrade rate` separately, it would be measuring something no other
set measures — and something an operations buyer would pay for. This is the strongest candidate for
the "originality" question in §6.

---

## 10. Known inconsistencies and caveats

1. **`run.pairs` and the pair ledger now agree.** `worker/cli.py` derives the published `pairs`
   list from the surviving pair set and labels OOD clones `ood_clone` rather than `twin`, so
   `pair_role == "twin"` always has a record (enforced by `tests/test_bundle_invariants.py`).
2. **Flip rate is computed over pairs with two parseable arms only.** Any "invariance" claim
   should be read with that in mind.
3. **`line_peak` has 15 items but 14 cached responses** at the time of this read.
4. **README drift is fixed:** it now lists gates G1–G7, 12 archetypes and the 3-sample default.
5. **Difficulty labels are unreliable** (§3.4). Do not use them in any external claim.
6. **One model.** Nothing here supports a sentence about "frontier multimodal models".
7. **No human baseline.** The 80.5% / 60.3% figures are other benchmarks' humans, not METER's.
8. **Props to the eval harness:** `limits` and `baseline_note` in `run.json` already state the
   sampling and model-availability caveats in the artefact itself. That is unusual and worth
   keeping — most repos bury this in a footnote.
9. **Tier-A covers 13.9% of the shipped set**, not all of it: `run.tier_a` is now computed from
   the published tasks and states its own coverage ratio. Read agreement as a sample, not a proof.
10. **Near-duplicates are reported, not blocked.** `run.duplicates` states that no gate rejects a
    near-duplicate image. Items are served from ~1,100 distinct images for ~2,000 tasks.

---

## The one-paragraph summary

METER is a well-engineered verification pipeline wrapped around a benchmark that is still too
small, too easy, and too lightly audited to be cited. The pipeline — typed spec, pixel oracle,
per-item reject codes, fault harness, twin pairs, measured text-only floor — is the real
contribution and is ahead of how most procedural VQA sets document their truth. The numbers say:
provenance is clean (G3 215/215, fault 84/84, text-only 2.8%, all consistent), but the measurement
is thin (n = 215, CI ±5.6 pp, one 26B model at 77.4%), the difficulty axis is broken, five of nine
labs-adoption criteria fail, and engineering hygiene is only partly there (18 tests and a CI workflow
that has never run on GitHub; no DB, no licence, no cost meter).
The fix is 6–8 weeks and mostly unglamorous: scale to 2,000, make the oracle independent, audit 200
items with humans, sample three times, hold out 500 — plus one item that is not unglamorous, a
compositional program IR, because scale alone will not move `threshold` off 14/14 or `bar_rank` off
11/11. The interesting science is already visible in the failure data — models never abstain, and
when they misread a dial they err *toward safety* — and that is the thing worth building the next
version around.
