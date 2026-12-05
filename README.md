# METER — a visual task factory for control-room dashboards

**M**ultimodal **E**valuation of **T**elemetry, **E**vidence and **R**eferences.

A pipeline that synthesises operations dashboards, compiles visual questions against them,
derives each answer twice from independent sources, and measures how accurately a multimodal
model reads the result. Shipped tasks come with a reference answer that was checked against
the rendered pixels, not just against the data that produced them.

## Why this problem

Control-room operators read bar charts, pressure dials, lamp strips and alarm tables under
time pressure. A model that misreads a dial angle or counts WARN rows where the table says CRIT
is not "slightly off" — it is the wrong escalation. Benchmarks built on natural photographs
measure a different skill, and older synthetic sets (CLEVR-style renders) have been saturated
by language priors. This factory targets the console-reading skill directly, and keeps a
record of *why* each shipped item is answerable.

## How the pieces fit

```
world spec (typed, seeded)      worker/world/spec.py
      │  constructive ground truth, no image code
      ▼
renderer + element registry     worker/render/scene.py
      │  Pillow, 1280×760 panels, bbox / occlusion / contrast per element
      ▼
question compiler              worker/tasks/compile.py
      │  12 archetypes: bar read, gauge zone, lamp count, alarm count,
      │  series peak, threshold, rank, abstain, and four composites
      │  (gauge-gated rank, taller series, alarm-gated lamps, count above peak)
      ▼
pixel oracles                  worker/verify/oracles.py
      │  re-derives the answer from the PNG alone: bar extent against
      │  axis calibration, needle angle against the dial ring, chip colour
      │  against the severity legend. No OCR, no model, no world spec.
      ▼
admission gates G1–G7          worker/gates/admission.py + worker/cli.py
      │  legibility, evidence sufficiency, dual provenance, discrimination,
      │  answer balance, text-only baseline, effective question
      ▼
fault-injection harness        worker/verify/inject.py
      │  mutates known-correct renders (bar shift, blank, chip colour, light,
      │  needle, series); a working oracle must catch every one
      ▼
eval runner                    worker/eval/run.py
      │  Gemini generateContent, cached per (model, task, prompt version)
      ▼
public/data/run.json + public/runs/<run-id>/*.png
      │
      ▼
Next.js console                app/  (health board, task explorer, run report)
```

**Dual provenance.** Every shipped task carries two answers: the *constructed* answer from the
typed spec, and the *oracle* answer re-derived from the PNG. A task only ships when both agree
inside the answer tolerance (gate G3). If the renderer truncates an axis, mis-maps a legend
colour or draws an unreadable label, the oracle disagrees, the item is quarantined, and the
rejection is recorded with its reason code. The model is therefore never blamed for a
rendering bug.

## Running it

```bash
# 1. build a run bundle (writes public/data/run.json + public/runs/<id>/)
python3 -m worker.cli build --run-id run-07 --specs 42 --seed 7 --fault-seeds 14

# 2. evaluate a model on the bundle (needs GEMINI_API_KEY; results are cached)
python3 -m worker.eval.run --models gemma-4-26b-a4b-it --baseline

# 3. the console
npm install
npm run dev          # http://localhost:3000
npm run build
```

The bundle is deterministic for a given `--seed`: same specs, same images, same answers.
Evaluation calls are cached in `worker/.cache/eval`, so a re-run costs nothing and only new
items hit the network.

## What the console shows

- **Health board** — yield, oracle agreement, fault detection, rejects by gate, why items were
  rejected, task mix by capability, constructed-vs-oracle agreement, and the text-only baseline
  once measured.
- **Task explorer** — filter by capability, difficulty or free text; inspect any task's image,
  both answers, its minimal-edit twin and its admission checks.
- **Run report** — Wilson intervals per model, abstention behaviour on blank panels, the
  paired-item flip rate, accuracy by capability × difficulty, and a failure gallery.

## Honest limits

- **One image family, one renderer.** Accuracy here says how a model reads *this* console
  language. It does not transfer to dashboards in general.
- **Free-tier model access.** The available Google key exhausted its daily quota for the
  current Gemini 3.x models (HTTP 429) and returned 503 for `gemma-4-31b-it`. The run reports
  whatever model it actually reached, and shows transport and parse failures separately from
  wrong answers; a call that never returned is never counted as a visual error.
- **Sampling is explicit.** The runner takes 3 samples per task at temperature 0.7 by default
  and reports pass@1, majority vote and item variance. The run-07 scores on the report page predate
  that default: they are single-sample temperature-0 calls, reused from cache through a
  compatibility key and labelled as such in the result file.
- **Admission gates remove ambiguous items before evaluation**, so the shipped set is easier
  than a raw generator would produce. The yield and the reject reasons are on the health board.
