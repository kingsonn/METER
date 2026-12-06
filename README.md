# METER — a visual task factory for control-room dashboards

**M**ultimodal **E**valuation of **T**elemetry, **E**vidence and **R**eferences.

METER builds synthetic operations dashboards, compiles questions against them, derives every
answer twice from independent sources, and scores a multimodal model on the result. The shipped
pack has one identity (`run.pack.id`), a published score, a sealed holdout and a human audit
that runs before any number is published.

## What it measures

Reading values off a dashboard: bar extents, gauge zones, threshold crossings, lamp and alarm
counts, series peaks, rankings, and compositions that join two panels. A model that misreads a
dial or counts WARN rows where the table says CRIT is the wrong escalation, not "slightly off".
Photographic benchmarks measure a different skill; CLEVR-style renders have been saturated by
language priors. This pack targets console reading and records why every item is answerable.

## Score a model in one command

```bash
make bench MODEL=gemma-4-26b-a4b-it PROVIDER=gemini
make bench MODEL=qwen/qwen3.8-27b PROVIDER=groq -- ARGS="--samples 1"
make bench MODEL=llava-1.6 PROVIDER=vllm BASE_URL=http://127.0.0.1:8000/v1 ARGS="--samples 1"
make bench MODEL=gemini-3.1-flash-lite PROVIDER=gemini ARGS="--sample 9 --samples 1 --baseline --dry-run"
```

Providers: `gemini` (native), any OpenAI-compatible server (`openai`, `groq`, `openrouter`,
`together`, `vllm`, `ollama`), and `anthropic`. The credential comes from `GEMINI_API_KEY`,
`GROQ_API_KEY`, … in the environment or the Vault; it never goes in a URL or a result file.

One run = one endpoint. When the provider rate-limits, the run waits for the stated reset and
continues; it never falls back to another provider, because the score would then describe an
endpoint nobody named. Spend is booked in `worker/.cache/eval/ledger.json` per UTC day, so two
runs on one day share one quota.

On a free tier, size the run to the quota before spending it: `--dry-run` prints the calls it
needs, the quota already used today and the minutes at the declared requests-per-minute. `--sample N`
walks each archetype evenly rather than taking its head, and `--baseline` scores the same tasks with
no image (the ceiling check). A day's slice is written into the report and the next invocation adds
its own rows, so a pack can be finished over several days; `--resume` reuses every call already on
disk instead of paying for it twice.

- results: `evals/results/<pack-id>__<endpoint>__<prompt>.json`, one file per run, never overwritten
- trace: `evals/traces/<pack-id>__<endpoint>__<prompt>.jsonl`, one line per call with tokens,
  latency, cost and the raw reply
- caps: `--max-calls`, `--max-usd` (needs `--usd-in/--usd-out`), `--rpm`, `--rpd`, `--tpm`
- resume: `--resume` continues the latest run for that pack and endpoint; it completes coverage
  and cannot raise a score

## The pack

```bash
python3 -m worker.cli build --run-id run-08 --specs 480 --seed 8   # bundle + images + audit sheet
python3 -m worker.cli audit-grade --sheet public/data/audit/audit-sheet.csv
make pack                                                          # dist/meter-1.0.tar.zst + manifest
```

`make pack` writes `dist/meter-1.0.tar.zst`, `dist/manifest.json` and `DATASET_CARD.md`, and
`make check` builds twice to prove the manifest is reproducible. The archive is `dist/meter-1.0.tar.gz`
where `zstd` is not on PATH; the manifest records which format it wrote. It never contains
`worker/holdout` (the sealed 267 items) or `data/audit` (the answer key).

## How the pieces fit

```
world spec (typed, seeded)      worker/world/spec.py
      │  constructive ground truth, no image code
      ▼
renderer + element registry     worker/render/scene.py
      │  Pillow, panels, bbox / occlusion / contrast per element
      ▼
question compiler              worker/tasks/compile.py  + worker/mix.py (declared mix)
      │  archetypes: bar read, gauge zone, lamp count, alarm count, series peak,
      │  threshold, rank, abstain, and four composites
      ▼
pixel oracles                  worker/verify/oracles.py
      │  re-derives the answer from the PNG alone: bar extent against axis
      │  calibration, needle angle against the dial ring, chip colour against
      │  the severity legend. No OCR, no model, no world spec.
      ▼
admission gates G1–G7          worker/gates/admission.py + worker/cli.py
      │  legibility, evidence sufficiency, dual provenance, discrimination,
      │  answer balance, text-only baseline, effective question
      ▼
eval harness                   worker/eval/run.py + providers.py + paired.py
      │  transport, pacing, ledger, trace, paired-evidence metrics, gate
      ▼
public/data/run.json + public/runs/<run-id>/*.png + public/data/audit/
      ▼
Next.js console                app/ (health board, task explorer, run report, blind audit)
```

**Dual provenance.** Every task carries the constructed answer from the typed spec and the
oracle answer re-derived from the PNG. It ships only when both agree inside tolerance (G3). A
truncated axis or a mis-mapped legend colour quarantines the item with a reason code, so the
model is never blamed for a rendering bug.

## The gate

A run ships only when accuracy is at least **0.70** and the text-only baseline is at most
**0.20**. The reference model's position inside the 0.60–0.85 band is reported; a cell at or
above 0.95 with n ≥ 30 is reported as saturated and blocks the run. Validity (is it the image
being measured?) and headroom (is there room to separate models?) are recorded separately, so a
blocked pack can stay green in tests without the floor moving.

## The blind audit

`public/data/audit/audit-sheet.csv` is a 30-item sheet with the answers withheld; the key sits at
`data/audit/audit-key.json`, outside the web root. Two judges answer independently, then
`worker.cli audit-grade` compares them. Agreement below 98% means the answer convention needs
fixing before any score counts. The lower of the two judges' accuracies is the human ceiling and
appears on the `/audit` page.

## Licence

Code MIT (`LICENSE`); images and generated data CC BY 4.0. Cite with `CITATION.cff`.

## Honest limits

- **One image family, one renderer.** Accuracy says how a model reads *this* console language.
- **Transport is reported apart from failure.** A call that never returned, or returned prose,
  is a parse or transport failure, never a wrong answer.
- **Sampling is explicit.** 3 samples at temperature 0.7 by default; pass@1, majority vote and
  item variance are reported separately and never compared across sample counts.
- **Gates remove ambiguous items before evaluation**, so the shipped set is easier than a raw
  generator's output. Yield and reject reasons are on the health board.
