# Run the factory

This page turns a seed into a dataset a lab can score without reading a line of METER's code:
`make factory` draws a pack, writes it out as `items.jsonl`, the images, a manifest and a
dataset card, and nothing in the output is hand-annotated. The grading half is two commands
depending on who runs inference: a predictions file from the lab, or METER calling the model.

Requirements: Python 3.11+, `pip install -r requirements.txt`.

## 1. Draw a pack

```bash
make factory RUN=run-f9 SPECS=16 SEED=9 FACTORY=/tmp/fac2
```

`FACTORY` is where the pack is written; leave it out and the pack lands in `factory/<RUN>`,
which git ignores. The target is two commands: `worker.cli build` with `--out` and
`--images-dir` pointing into that directory, then `worker.export` over the bundle it wrote.

Real output from that command (28 s on a laptop):

```
python3 -m worker.export --bundle "/tmp/fac2/run.json" --out "/tmp/fac2"
68 items, 13 scenes, 20 couples, 46 images -> /tmp/fac2/items.jsonl
  manifest /tmp/fac2/manifest.json (sha256 44db5b520bad9ee3)
pack run-f9: /tmp/fac2/items.jsonl, /tmp/fac2/runs, /tmp/fac2/manifest.json, /tmp/fac2/DATASET_CARD.md
```

The directory is the whole deliverable:

```
/tmp/fac2/run.json          the bundle the app and the runner read
/tmp/fac2/items.jsonl       one line per item: question, answer, image path, sha256
/tmp/fac2/runs/run-f9/      46 PNGs, the images the items name
/tmp/fac2/manifest.json     pack id, generator hash, counts, items-file hash
/tmp/fac2/DATASET_CARD.md   the same numbers as prose, for a reviewer
```

## 2. Prove the build is reproducible

```bash
make factory RUN=run-f9 SPECS=16 SEED=9 FACTORY=/tmp/fac3
diff -q /tmp/fac2/items.jsonl /tmp/fac3/items.jsonl
diff <(cd /tmp/fac2/runs/run-f9 && sha256sum *.png) \
     <(cd /tmp/fac3/runs/run-f9 && sha256sum *.png)
```

Both `diff`s print nothing: the same seed, spec count and run id give the same items and
byte-identical images. That is what makes `pack_id` worth quoting — it hashes the generator
sources, the seed, the spec count and the gate constants, so two packs with one id are the
same measurement, and `manifest.json` is the receipt.

## 3. Score it from a predictions file

A lab that runs its own inference never hands over an endpoint. It writes one JSON object per
item — `{"id": "...", "answer": "..."}`, or `{"id": "...", "answers": ["...", "..."]}` for k
samples — and grades it:

```bash
make grade PACK=/tmp/fac2 PREDICTIONS=answers.jsonl OUT=/tmp/fac2/score.json
```

Real output, grading a file of the pack's own answers (an oracle, so 1.0 by construction):

```
68 items
oracle: accuracy 1.0 (48/48), CI 1.0-1.0, scenes 13, parse failures 0, unanswered 0, pairs 20, abstain units 13
```

48 of 68, because twins are the paired panel: a couple is measured by its flip rate, so the
20 twins are reported under `pairs`, not inside the headline. The same run also prints how
much of the pack the file covers before scoring anything:

```
{
 "items": 68,
 "answered": 68,
 "unknown_ids": [],
 "n_unknown": 0,
 "missing": [],
 "n_missing": 0
}
```

An id the pack does not carry stops the run, because a mis-typed id would otherwise score as
a very wrong answer. An id the pack carries that the file does not answer is reported as
coverage, not as a failure: a lab scoring one split is measuring that split.

## 4. Or have METER call the model

```bash
python3 -m worker.eval.run --provider groq --model <model id> \
  --bundle /tmp/fac2 --images-root /tmp/fac2 --sample 48
```

`--bundle` accepts a pack directory or a bundle JSON, and `--images-root` is the directory the
pack's `/runs/...` paths resolve against; leave it out and it is derived from the bundle
(`public/` for the shipped pack, the bundle's own directory for a factory build). Without
`--bundle` both default to the committed pack. Quota, resume and the controls are unchanged —
see [score-your-model.md](score-your-model.md).

## 5. Grade the same pack offline later

If the model was called once and the answers were kept, the answers are the measurement. This
replays a recorded run through the offline path and gets its numbers back:

```bash
python3 -m worker.eval.run --predictions answers.jsonl --label gemini-3.1-flash-lite --out score.json
```

The live runner and the file path share one scorer, `worker.eval.report.score`: same parse, same
scene-clustered interval, same per-capability rows. `tests/test_factory_export.py` pins it by
recomputing the shipped report from its own `answers` map, so a change that only one path sees
fails the suite.

## What is not in the dataset

The sealed arm (`worker/holdout/index.json`) is not exported and never travels with a pack; the
gate bookkeeping (`tier_a`, `registry`, `checks`) stays in the bundle for the report. Neither is
needed to score: `items.jsonl` plus `runs/` is complete.

## Troubleshooting

`items name an image that is not on disk` — the bundle was copied away from its `runs/`.
Point `--images-root` at the directory that holds `run-<id>/`.

`unknown ids` — the predictions file names ids the pack does not carry, usually from a
different seed. Compare `manifest.json` → `pack_id` on both sides.

`no run.json in <dir>` — `--bundle` was given a directory that is not a pack. Pass the pack
directory (the one holding `run.json` and `runs/`) or the bundle file itself.
