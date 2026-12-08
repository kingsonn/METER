# Score your model

This page scores an endpoint on the published pack, inside whatever quota it has, and reads
the record it writes back. It assumes the pack exists; if it does not, run
[build-a-pack.md](build-a-pack.md) first.

## 1. Plan the run before spending a call

```bash
python3 -m worker.eval.run --provider gemini --model gemini-3.1-flash-lite \
  --sample 104 --dry-run
```

`--dry-run` prints the sample size, the prompt version and the quota the plan needs, and
calls nothing. Do this first: it tells you whether the plan fits in today's allowance. Real
output from a small plan:

```
{
 "pack": "pk1-5df5cfbcb69a27fc",
 "tasks": 260,
 "samples": 3,
 "endpoints": [
  {
   "provider": "gemini",
   "model": "gemini-3.1-flash-lite",
   "key_env": "GEMINI_API_KEY",
   "key_set": true,
   "image_calls": 780,
   "baseline_calls": 0,
   "rpm": 10,
   "rpd": 250,
   "calls_today": 237,
   "minutes_at_rpm": 78.0
  }
 ]
}
```

Read `calls_today` before `rpd`: a plan that fits the day but not the minute is a slow run,
not a blocked one. `samples: 3` means three replies per item by default; `--samples 1` is one
pass and is recorded as such in the arm.

`--provider` accepts `gemini`, `openai`, `groq`, `openrouter`, `together`, `vllm`, `ollama`
and `anthropic`; `--base-url` points the same code at any OpenAI-compatible server. The key
comes from the environment, never from a flag:

```bash
export GEMINI_API_KEY=...      # or GROQ_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY,
                               #    OPENROUTER_API_KEY, TOGETHER_API_KEY
```

## 2. Score the image arm

```bash
python3 -m worker.eval.run --provider gemini --model gemini-3.1-flash-lite --sample 104
```

What happens, in order:

1. items are sampled per archetype (`--sample` is a cap per archetype, not a total);
2. each call sends the PNG plus the `v4` prompt and expects `{"answer": ...}`;
3. the reply is graded with the item's tolerance or its label rule;
4. `parse_failure` and `transport_failure` are recorded apart from a wrong answer;
5. accuracy is recomputed with a cluster bootstrap over scenes;
6. the shipping gate is applied, and the arm is written into `public/data/run.json`.

That last step is a write to the bundle the run read: scoring the shipped pack replaces its
record, even a `--limit 3` smoke run. `git checkout public/data/run.json` restores the shipped
record; `make factory` builds a pack of your own to score instead.

## 3. Score the control on the same items

```bash
python3 -m worker.eval.run --provider gemini --model gemini-3.1-flash-lite --sample 104 --baseline
```

Same items, same prompt, **no image**. The gap between the two arms is the multimodal claim.
A text-only arm above 0.20 blocks shipping: the pack would be answerable without looking.

## 4. Read the record

```bash
python3 - <<'PY'
import json
ev = json.load(open("public/data/run.json"))["run"]["eval"]
print("prompt", ev["prompt_version"], "gate", ev["shipping_gate"])
for arm in [*ev["models"], *ev["baselines"]]:
    print(f'{arm["model"]:28} {arm["mode"]:9} n={arm["n"]:4} '
          f'acc={arm["accuracy"]:.3f} ci=[{arm["ci_low"]:.3f},{arm["ci_high"]:.3f}] '
          f'parse={arm["parse_failures"]} transport={arm["transport_failures"]}')
PY
```

Then look at the failure structure, which is where the useful information is:

- `by_capability` — where the model actually fails (bar reading versus a gated alarm count);
- `by_split` — whether the variant axes cost accuracy;
- `by_archetype` — the raw cells, each with its own interval;
- `pairs` — flip rate and invariance when one detail changes;
- `abstain` — the four quadrants, per condition.

`/report` renders the same record, with a failure gallery per capability.

## 5. Stay inside a quota

| Flag | Bounds |
|---|---|
| `--rpm` / `--rpd` | requests per minute and per UTC day |
| `--tpm` | tokens per minute |
| `--max-calls` | total calls for this run |
| `--max-usd` with `--usd-in` / `--usd-out` | spend for this run |
| `--concurrency` | parallel calls; 1 is slowest and gentlest |

The ledger is `worker/.cache/eval/ledger.json` (git-ignored), per endpoint, and it books the
tokens a call actually used. When the provider rate-limits, the run waits for the reset the
provider named — not a fixed sleep — then continues. A run stopped by its own cap reports
the items it did not ask.

## 6. Resume instead of starting over

```bash
python3 -m worker.eval.run --provider groq --model <id> --sample 104 --resume
```

`--resume` continues the latest run for the same pack and endpoint from the answers already
recorded, so a daily cap costs a day, not the work. Answers are cached per item and prompt
version in `worker/.cache/eval/`.

## 7. Score the sealed arm

```bash
python3 -m worker.eval.run --provider gemini --model gemini-3.1-flash-lite --sealed
```

The sealed items live in `worker/holdout/`, never in the bundle or the tarball. The result is
recorded under `run.eval.sealed` and never enters the public headline or the gate. Run it
after the public arm, and compare the two: a large gap is the overfitting signal a reviewer
looks for.

## 8. Score a file instead of an endpoint

A lab that will not hand METER an API key runs its own inference and brings the answers back:

```bash
python3 -m worker.eval.run --predictions answers.jsonl --label <model> --out score.json
```

One line per item, `{"id": "...", "answer": "..."}` or `{"id": "...", "answers": ["...", "..."]}`
for k samples. Nothing is sent anywhere. Both this path and the live one grade with
`worker.eval.report.score`, so the interval, the per-capability rows and the pair metrics are
the same computation — see [factory.md](factory.md) for the file format in full and
`worker.grade` for the standalone entry point. `--bundle` and `--images-root` point either
path at a pack other than the committed one.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `image` arm scores like the text-only arm | the image path did not resolve to a file | check that every `image` path exists under `public/runs/`; `pytest tests/test_eval_providers.py -q` asserts it |
| accuracy is 0 on one archetype with 0 correct | every reply failed to parse | read `answers[].raw`; fix the prompt/schema, not the model |
| the run stops immediately | `--max-calls` or `--max-usd` too low, or the daily ledger is spent | `--dry-run` shows both |
| `--max-usd` errors on startup | prices missing | pass `--usd-in` and `--usd-out` |
| a resumed run re-asks everything | different prompt version or endpoint | the cache key includes both; resume the matching arm |
