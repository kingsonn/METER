# Build a pack

This page builds a pack from a seed, checks it, and explains which numbers move when you do.
Read [../explanation/architecture.md](../explanation/architecture.md) first if you want to
know why each stage exists.

Requirements: Python 3.11+, `pip install -r requirements.txt`.

## 1. Build a small pack first

```bash
python3 -m worker.cli build --run-id demo --specs 24 --seed 99 \
  --out /tmp/demo/run.json --images-dir /tmp/demo/img
```

`--out` and `--images-dir` keep the committed pack untouched. A 24-spec build takes about
40 seconds on a laptop and exercises every stage: specs, compile, render, the four
witnesses, the seven gates and the bundle.

Real output from that command:

```
{
 "run": "demo",
 "candidates": 124,
 "admitted": 107,
 "yield": 0.863,
 "oracle_agreement": 1.0,
 "fault_detection": 1.0,
 "fault_clean": 1.0,
 "gates": {
  "G1": 0,
  "G2": 0,
  "G3": 0,
  "G4": 4,
  "G5": 13,
  "G6": 0,
  "G7": 0
 }
}
```

The exact numbers depend on your seed and spec count; the shape does not.

## 2. Prove it is deterministic

```bash
python3 -m worker.cli build --run-id demo --specs 24 --seed 99 \
  --out /tmp/demo/run2.json --images-dir /tmp/demo/img2
diff <(cd /tmp/demo/img/demo && sha256sum *.png) \
     <(cd /tmp/demo/img2/demo && sha256sum *.png) && echo "pixels identical"
diff /tmp/demo/run.json /tmp/demo/run2.json
```

The first diff must be empty. The second reports exactly one line, `run.created_at`, which
is the build clock; everything else — every item, every gate outcome, the pack id — is
identical:

```
6c6
<   "created_at": "2026-12-06T10:43:14+00:00",
---
>   "created_at": "2026-12-06T10:44:04+00:00",
```

If more than the clock differs, something in the pipeline reads filesystem order or a
Python hash, which is a bug rather than a config.

## 3. Build the pack the docs describe

```bash
python3 -m worker.cli build --run-id run-08 --specs 480 --seed 8
```

That writes `public/data/run.json` and `public/runs/run-08/`, the paths the console reads.
It takes several minutes: 2,730 candidates are rendered, read twice, injected, hashed and
gated.

## 4. Check what the gates refused

Every rejection is in the bundle, with an example:

```bash
python3 - <<'PY'
import json
run = json.load(open("public/data/run.json"))
for gate in run["gates"]:
    print(gate["id"], gate["name"], gate["rejected"], "—", gate["detail"])
for reject in run["rejects"]:
    example = reject["examples"][0]
    print(reject["gate"], example["task_id"], example["detail"])
PY
```

A gate with a high rejection count is not a failure of the build: G5 drops items until no
answer dominates its archetype, and G7 drops questions whose clause can be pruned away.

## 5. Look at the items

```bash
npm run dev
```

- `/` — funnel, rejects by gate, the mix;
- `/tasks?q=<id>` — one item: question, constructive answer, oracle answer, delta, gates,
  twin. `q` matches id, question, answer or capability;
- `/tasks?cap=abstention` — every abstention item; the archetype and split filters are in
  the page itself.

## 6. Refresh what depends on the bundle

```bash
python3 scripts/export_eval.py          # evals/meter-eval.jsonl from the bundle
python3 scripts/docs_numbers.py --write # every table in README and docs/
python3 -m pytest -q
```

`export_eval.py` is required before packaging, because `scripts/package.py` refuses to build
when the case list and the bundle disagree.

## What moves when you rebuild

| Input | Changes | Does not change |
|---|---|---|
| `--seed` | specs, pixels, answers, the pack id, the whole bundle | the mix table, the gates, the tolerance rule |
| `--specs` | item count, scenes, the pack id | per-item truth for any scene both builds share a seed index for |
| a generator edit | the pack id, and `tests/test_pack_and_stats.py` fails until you rebuild | the committed bundle, until you rebuild |
| a gate constant | the pack id | nothing else, until you rebuild |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `test_pack_and_stats` fails after a generator edit | the bundle is older than the code | rebuild with the shipped arguments (`--specs 480 --seed 8`) |
| a build is very slow | grading is per candidate | build small first, then the full pack |
| `yield` collapses | a gate is rejecting everything — usually G2 on a new render option | read `run.gates[].detail` and `run.rejects[]` |
| docs tables go stale | the bundle changed | `python3 scripts/docs_numbers.py --write` |
