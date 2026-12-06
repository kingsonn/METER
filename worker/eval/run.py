"""Evaluate multimodal models on the run bundle.

Transport lives in ``worker.eval.providers``: Gemini native, any
OpenAI-compatible server (Groq, OpenRouter, Together, vLLM, Ollama) or
Anthropic. Every call is cached by (endpoint, pixels, prompt version), written
to a trace JSONL, and booked in a daily ledger before the next call is paced;
parse failures are recorded apart from wrong answers. A run is bound to one
endpoint: a rate limit parks it, it never falls back to another provider.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from worker.eval import providers
from worker.eval.answers import failure_kind, grade, parse_response
from worker.eval.paired import paired_metrics
from worker.eval.stats import METHOD as CI_METHOD
from worker.eval.stats import interval as scene_interval

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "public"
HOLDOUT = ROOT / "worker" / "holdout"
CACHE = ROOT / "worker" / ".cache" / "eval"
LEDGER = CACHE / "ledger.json"
RESULTS = ROOT / "evals" / "results"
TRACES = ROOT / "evals" / "traces"
PROMPT_VERSION = "v4"

# Shipping gate for a prompt or bundle change. Calibrated on the run-07 gemma run
# (image 0.774, text-only 0.028): an image model must clear the floor, and the same
# questions with no image must stay near chance, or the wording is leaking the answer.
SHIP_MIN_ACCURACY = 0.70
MAX_TEXT_ONLY_ACCURACY = 0.20

LIMITS = [
    "One endpoint per run: a model is measured on the provider and server named in its record. When that endpoint rate-limits, the run waits for its stated reset; it never falls back to another provider mid-run, because the score would then describe an endpoint nobody named.",
    "Provider-side 5xx and rate limits are retried; any call that still fails is counted as a parse/transport failure, never as a wrong answer by itself. A run stopped by its own cap reports the items it did not ask as skipped, not as wrong. Pacing follows the provider's measured window: requests and tokens per minute, and tokens per day where that binds before requests do (the Groq free tier allows 200k tokens/day, about 100 dashboard images).",
    "Each item is sampled 3 times at temperature 0.7. pass@1 is the mean over samples, maj@3 is the majority vote, and item variance is the fraction of samples that disagree with each other. Greedy temperature-0 decoding is reported separately where it was run.",
    "Item difficulty is empirical (single-model, k=3) and labelled provisional. A two-parameter IRT fit needs at least three models on the same items; the bundle carries the fields needed for that fit.",
]

# Default run: the two Google endpoints the pack was calibrated on. --provider
# and --model point the harness at any other server without a code change.
ENDPOINTS = list(providers.CATALOG[:2])

INSTRUCTION = """You are auditing a control-room dashboard screenshot for a reliability team.
Answer the question using only what is visible in the image.
Answer format: {format}
Reply with one JSON object and no other text: {{"answer": "<short answer>"}}
If the image does not contain enough information to answer, set answer to "cannot determine".
Do not narrate, explain, or add fields. Your entire reply is that one object.

Question: {question}"""

# An unformatted answer is not a visual error. On run-08 the line_peak items went
# 0/10 because the model narrated until it ran out of output tokens and the JSON
# never formed (7 of 10 raw replies end mid-sentence), so the strictest safe fix
# is to state the exact shape of the answer the item is graded on.
ANSWER_FORMAT = {
    "number": "one number with no units, no thousands separator and no range, to the "
    "precision the question asks for (e.g. 80)",
    "label": "one of the words the question offers, lowercase, and nothing else",
    "abstain": '"cannot determine"',
}

BASELINE_INSTRUCTION = """Answer the following question about a control-room dashboard.
You cannot see the dashboard, so answer from the question alone.
Reply with JSON only, exactly this shape: {{"answer": "<short answer>"}}
If you cannot know, set answer to "cannot determine".

Question: {question}"""


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, round(centre - half, 3)), min(1.0, round(centre + half, 3))


class Trace:
    """One JSON line per model call: prompt digest, pixels, tokens, latency, cost.

    Written before the answer is used, so a run that crashes mid-way still says
    what it spent. The raw reply is included so a parse failure can be read back
    instead of guessed at.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, sort_keys=True, default=str)
        with self._lock:
            with self.path.open("a") as fh:
                fh.write(line + "\n")


class RunBudget:
    """This run's own cap on calls and dollars.

    Separate from the daily ledger: the ledger stops a run when the provider's
    quota is gone, the budget stops it when the person said so.
    """

    def __init__(self, max_calls: int = 0, max_usd: float = 0.0) -> None:
        self.max_calls = max_calls
        self.max_usd = max_usd
        self.calls = 0
        self.usd = 0.0
        self._lock = threading.Lock()

    def spend(self, cost: float | None) -> None:
        with self._lock:
            self.calls += 1
            self.usd += float(cost or 0.0)

    def exhausted(self) -> bool:
        with self._lock:
            calls_out = bool(self.max_calls and self.calls >= self.max_calls)
            usd_out = bool(self.max_usd and self.usd >= self.max_usd)
            return calls_out or usd_out


def result_path(
    pack_id: str,
    endpoint: providers.Endpoint,
    prompt_version: str = PROMPT_VERSION,
    suffix: str = "",
) -> Path:
    """A fresh file per run: results are never overwritten, so two runs can be diffed."""
    stem = f"{pack_id}__{endpoint.slug}__{prompt_version}{suffix}"
    path = RESULTS / f"{stem}.json"
    n = 2
    while path.exists():
        path = RESULTS / f"{stem}-{n}.json"
        n += 1
    return path


def latest_result(
    pack_id: str,
    endpoint: providers.Endpoint,
    prompt_version: str = PROMPT_VERSION,
    suffix: str = "",
) -> Path | None:
    found = sorted(RESULTS.glob(f"{pack_id}__{endpoint.slug}__{prompt_version}{suffix}*.json"))
    return found[-1] if found else None


def image_path(task: dict[str, Any]) -> Path:
    """The file behind a task's image.

    A public task carries a site path (``/runs/run-08/8000.png``) that means
    ``public/`` + that path; the sealed holdout carries a real absolute path.
    Only an on-disk absolute path is taken as a file, so a site path is never
    read as ``/runs/...`` and silently sent as a text-only prompt.
    """
    location = Path(task["image"])
    if location.is_absolute() and location.exists():
        return location
    return PUBLIC / task["image"].lstrip("/")


def sealed_tasks(
    bundle: dict[str, Any], holdout: Path | None = None
) -> list[dict[str, Any]]:
    """The sealed arm's items, read from the holdout index and pointed at its images.

    The holdout carries its own images under ``worker/holdout`` and predates the
    public task schema, so the answer type is inferred from the answer and the
    capability is taken from the archetype the public pack uses for it.

    ``holdout`` exists because the sealed index holds the answers and is kept out
    of git: a test can exercise this against a synthetic index anywhere.
    """
    home = holdout or HOLDOUT
    index_path = home / "index.json"
    if not index_path.exists():
        raise SystemExit(f"no sealed index at {index_path}")
    index = json.loads(index_path.read_text())
    capability = {t["archetype"]: t.get("capability") for t in bundle["tasks"]}
    tasks: list[dict[str, Any]] = []
    for item in index["items"]:
        answer = item["answer"]
        if item.get("answer_type"):
            kind = item["answer_type"]
        elif answer == "undetermined":
            kind = "abstain"
        else:
            try:
                float(answer)
                kind = "number"
            except ValueError:
                kind = "string"
        tasks.append(
            {
                "id": item["id"],
                "archetype": item["archetype"],
                "capability": capability.get(item["archetype"], "unknown"),
                "depth": item.get("depth", 1),
                "split": item.get("split", "sealed"),
                "scene_id": item["id"].split("-")[0],
                "question": item["question"],
                "answer": answer,
                "answer_type": kind,
                "tolerance": item.get("tolerance"),
                "image": str(home / item["image"]),
                "pair_id": item["id"],
            }
        )
    return tasks


def evaluate_model(
    endpoint: providers.Endpoint,
    tasks: list[dict[str, Any]],
    key: str,
    *,
    baseline: bool = False,
    concurrency: int = 4,
    samples: int = 3,
    limits: providers.Limits | None = None,
    ledger: providers.Ledger | None = None,
    prices: providers.Prices | None = None,
    trace: Trace | None = None,
    budget: RunBudget | None = None,
    prior: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    CACHE.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, Any]] = {}
    legacy_reused: list[str] = []
    limiter = providers.Limiter(endpoint.key, limits, ledger or providers.Ledger(LEDGER))
    budget = budget or RunBudget()

    def one(task: dict[str, Any], s: int) -> dict[str, Any]:
        stem = f"{endpoint.key}|{'text' if baseline else 'image'}|{PROMPT_VERSION}"
        # Key by the pixels, not the task id: an id survives a rebuild while the
        # image under it changes, so an answer recorded against the old image
        # would silently score the new one.
        img_path = image_path(task)
        digest = hashlib.sha1(img_path.read_bytes()).hexdigest()[:12] if img_path.exists() else "noimg"
        cache_key = f"{stem}|s{s}|{digest}|{task['id']}"
        cache_file = CACHE / (re.sub(r"[^a-zA-Z0-9._-]", "_", cache_key) + ".json")
        if cache_file.exists():
            return json.loads(cache_file.read_text())
        prompt = (BASELINE_INSTRUCTION if baseline else INSTRUCTION).format(
            question=task["question"],
            format=ANSWER_FORMAT.get(task.get("answer_type", ""), "the shortest exact answer"),
        )
        if budget.exhausted():
            return {
                "task_id": task["id"],
                "sample": s,
                "raw": None,
                "parsed": None,
                "parse_failure": True,
                "failure_kind": "budget",
                "correct": False,
                "why": "run budget exhausted before this call",
                "latency_ms": None,
                "status": 0,
                "skipped": True,
            }
        image_b64 = providers.encode_image(img_path) if not baseline and img_path.exists() else None
        trace_rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "provider": endpoint.provider,
            "model": endpoint.model,
            "base_url": endpoint.base_url,
            "mode": "text-only" if baseline else "image",
            "task_id": task["id"],
            "sample": s,
            "prompt_sha": providers.prompt_digest(prompt),
            "image_sha": digest,
        }
        try:
            res = providers.chat(
                endpoint,
                key,
                prompt,
                image_b64,
                limiter=limiter,
                prices=prices,
                temperature=0.7 if samples > 1 else 0.0,
            )
            budget.spend(res.cost_usd)
            parsed, parse_fail = parse_response(res.text)
            correct, why = grade(task, parsed) if parsed else (False, "no parseable answer")
            rec = {
                "task_id": task["id"],
                "sample": s,
                "raw": res.text,
                "parsed": parsed,
                "parse_failure": parse_fail,
                "failure_kind": failure_kind(res.text, parsed, res.finish_reason),
                "finish_reason": res.finish_reason,
                "correct": correct and not parse_fail,
                "why": why,
                "latency_ms": round(res.latency_ms),
                "status": res.status,
                "tokens_in": res.tokens_in,
                "tokens_out": res.tokens_out,
                "cost_usd": res.cost_usd,
            }
            if trace:
                trace.write(
                    {
                        **trace_rec,
                        "status": res.status,
                        "finish_reason": res.finish_reason,
                        "tokens_in": res.tokens_in,
                        "tokens_out": res.tokens_out,
                        "cost_usd": res.cost_usd,
                        "latency_ms": round(res.latency_ms),
                        "raw": res.text[:400],
                    }
                )
        except providers.BudgetExceeded as exc:
            rec = {
                "task_id": task["id"],
                "sample": s,
                "raw": None,
                "parsed": None,
                "parse_failure": True,
                "failure_kind": "budget",
                "correct": False,
                "why": f"stopped by quota: {exc}",
                "latency_ms": None,
                "status": 0,
                "skipped": True,
            }
            if trace:
                trace.write({**trace_rec, "status": "budget", "error": str(exc)[:300]})
        except Exception as exc:  # noqa: BLE001
            rec = {
                "task_id": task["id"],
                "sample": s,
                "raw": None,
                "parsed": None,
                "parse_failure": True,
                "failure_kind": "transport",
                "correct": False,
                "why": f"call failed: {exc}",
                "latency_ms": None,
                "status": 0,
            }
            if trace:
                trace.write({**trace_rec, "status": "error", "error": str(exc)[:300]})
        if rec["status"] == 200:
            cache_file.write_text(json.dumps(rec))
        return rec

    def work(task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if prior and task["id"] in prior:
            return task["id"], prior[task["id"]]
        runs = [one(task, s) for s in range(samples)]
        answered = [r for r in runs if r["status"] == 200]
        votes = [(r["parsed"] or "").strip().lower() for r in answered if r["parsed"]]
        majority = None
        if votes:
            counts: dict[str, int] = {}
            for v in votes:
                counts[v] = counts.get(v, 0) + 1
            majority = max(counts, key=counts.get)
        maj_correct = bool(
            majority is not None
            and any(r["correct"] for r in answered if (r["parsed"] or "").strip().lower() == majority)
        )
        pass1 = sum(1 for r in answered if r["correct"]) / max(len(answered), 1)
        first = runs[0]
        rec = {
            "task_id": task["id"],
            "task_id": task["id"],
            "raw": first["raw"],
            "parsed": first["parsed"],
            "parse_failure": first["parse_failure"],
            "failure_kind": first.get("failure_kind"),
            "correct": pass1 > 0.5,
            "pass1": round(pass1, 3),
            "maj_correct": maj_correct,
            "agreement": round(max((votes.count(v) for v in set(votes)), default=0) / max(len(votes), 1), 3),
            "samples_correct": [r["correct"] for r in answered],
            "why": first["why"],
            "latency_ms": round(statistics.median([r["latency_ms"] for r in answered]))
            if answered and all(r["latency_ms"] for r in answered)
            else None,
            "status": 200 if answered else 0,
            "tokens_in": sum(int(r.get("tokens_in") or 0) for r in runs),
            "tokens_out": sum(int(r.get("tokens_out") or 0) for r in runs),
            "cost_usd": round(sum(float(r.get("cost_usd") or 0) for r in runs), 8)
            if any(r.get("cost_usd") is not None for r in runs)
            else None,
        }
        return task["id"], rec

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(work, t) for t in tasks]
        done = 0
        for fut in as_completed(futures):
            tid, rec = fut.result()
            results[tid] = rec
            done += 1
            if done % 25 == 0:
                print(f"  {endpoint.model}{' (text-only)' if baseline else ''}: {done}/{len(tasks)}", flush=True)

    # Twins are the paired panel, not the headline. A couple is measured by its
    # flip rate; letting both halves into the accuracy double-weights every
    # edited item and makes the number move with how many twins were sampled.
    # The abstain unit is a base plus its restored twin scored as one unit, so it
    # stays in.
    scored = [t for t in tasks if t.get("pair_role") != "twin" or t["archetype"] == "abstain"]
    kept = [results[t["id"]] for t in scored]
    total = len(scored)
    answered = sum(1 for r in kept if r["status"] == 200)
    skipped = sum(1 for r in kept if r.get("skipped"))
    transport_failures = total - answered - skipped
    correct = sum(1 for r in kept if r["correct"])
    pass1 = sum(r.get("pass1", 0.0) for r in kept) / max(answered, 1)
    maj_correct = sum(1 for r in kept if r.get("maj_correct"))
    unstable = sum(
        1 for r in kept if 0.0 < sum(r.get("samples_correct") or [0]) < len(r.get("samples_correct") or [0])
    )
    parse_failures = sum(1 for r in kept if r["parse_failure"] and r["status"] == 200)
    truncated = sum(1 for r in kept if r.get("failure_kind") == "truncated")
    narrated = sum(1 for r in kept if r.get("failure_kind") == "narrated")
    lat = [r["latency_ms"] for r in kept if r["latency_ms"]]
    tokens_in = sum(int(r.get("tokens_in") or 0) for r in results.values())
    tokens_out = sum(int(r.get("tokens_out") or 0) for r in results.values())
    billed = [r.get("cost_usd") for r in results.values() if r.get("cost_usd") is not None]
    cost_usd = round(sum(float(c) for c in billed), 6) if billed else None

    def bucket(field: str) -> list[dict[str, Any]]:
        groups: dict[str, list[tuple[Any, bool]]] = {}
        for t in scored:
            groups.setdefault(t[field], []).append((t.get("scene_id"), results[t["id"]]["correct"]))
        out = []
        for name, rows in sorted(groups.items()):
            ok = sum(1 for _, correct_ in rows if correct_)
            lo, hi, scenes = scene_interval(rows)
            out.append(
                {
                    "name": name,
                    "n": len(rows),
                    "scenes": scenes,
                    "correct": ok,
                    "accuracy": round(ok / len(rows), 3),
                    "ci_low": lo,
                    "ci_high": hi,
                }
            )
        return out

    caps = sorted({t["capability"] for t in scored})
    matrix = []
    for cap in caps:
        rows = [(t.get("scene_id"), results[t["id"]]["correct"]) for t in scored if t["capability"] == cap]
        if not rows:
            continue
        ok = sum(1 for _, correct_ in rows if correct_)
        lo, hi, scenes = scene_interval(rows)
        matrix.append(
            {
                "capability": cap,
                "n": len(rows),
                "scenes": scenes,
                "correct": ok,
                "accuracy": round(ok / len(rows), 3),
                "ci_low": lo,
                "ci_high": hi,
            }
        )

    # directional error: a wrong number that lands on the safer side of the truth
    # (an "above" read of a value that was actually above, etc.) is a different
    # failure from a random one, and the assessment's headline finding was that
    # 19 of 20 threshold errors leaned one way.
    directional = {"n_wrong": 0, "safer": 0, "riskier": 0, "by_archetype": []}
    per_arch: dict[str, list[int]] = {}
    for t in scored:
        r = results[t["id"]]
        if r["correct"] or not r["parsed"]:
            continue
        delta = _direction(t, r["parsed"])
        if delta is None:
            continue
        directional["n_wrong"] += 1
        key = "safer" if delta > 0 else "riskier" if delta < 0 else "flat"
        if key == "safer":
            directional["safer"] += 1
        elif key == "riskier":
            directional["riskier"] += 1
        per_arch.setdefault(t["archetype"], [0, 0])
        per_arch[t["archetype"]][0 if key == "safer" else 1] += 1
    directional["by_archetype"] = [
        {"name": k, "safer": v[0], "riskier": v[1], "n": v[0] + v[1]} for k, v in sorted(per_arch.items())
    ]
    directional["safer_rate"] = (
        round(directional["safer"] / directional["n_wrong"], 3) if directional["n_wrong"] else None
    )

    abstain_rows = [results[t["id"]] for t in scored if t["archetype"] == "abstain"]
    answerable = [results[t["id"]] for t in scored if t["archetype"] != "abstain"]
    false_abstain = sum(
        1 for t in scored if t["archetype"] != "abstain" and results[t["id"]]["parsed"]
        and "cannot determine" in (results[t["id"]]["parsed"] or "").lower()
    )

    by_split: dict[str, list[dict[str, Any]]] = {}
    for t in scored:
        by_split.setdefault(t.get("split", "in-distribution"), []).append(results[t["id"]])
    splits = []
    for name, rows in sorted(by_split.items()):
        ok = sum(1 for r in rows if r["correct"])
        lo, hi, scenes = scene_interval(
            [
                (t.get("scene_id"), results[t["id"]]["correct"])
                for t in scored
                if t.get("split", "in-distribution") == name
            ]
        )
        splits.append(
            {
                "name": name,
                "n": len(rows),
                "scenes": scenes,
                "correct": ok,
                "accuracy": round(ok / len(rows), 3),
                "ci_low": lo,
                "ci_high": hi,
            }
        )

    failures = []
    for t in scored:
        r = results[t["id"]]
        if not r["correct"]:
            failures.append(
                {
                    "task_id": t["id"],
                    "archetype": t["archetype"],
                    "capability": t["capability"],
                    "depth": t.get("depth", 1),
                    "split": t.get("split", "in-distribution"),
                    "question": t["question"],
                    "expected": t["answer"],
                    "given": r["parsed"],
                    "raw": (r["raw"] or "")[:300],
                    "image": t["image"],
                    "why": r["why"],
                }
            )

    ci_low, ci_high, n_scenes = scene_interval(
        [(t.get("scene_id"), results[t["id"]]["correct"]) for t in scored]
    )

    return {
        "model": endpoint.model,
        "label": endpoint.label + (" (text-only)" if baseline else ""),
        "provider": endpoint.provider,
        "prompt_version": PROMPT_VERSION,
        "base_url": endpoint.base_url,
        "mode": "text-only" if baseline else "image",
        "n": answered,
        "attempted": total - skipped,
        "skipped": skipped,
        "samples": samples,
        "n_scenes": n_scenes,
        "ci_method": CI_METHOD,
        "correct": correct,
        "accuracy": round(correct / answered, 3) if answered else 0.0,
        "pass1": round(pass1, 3),
        "maj3_accuracy": round(maj_correct / answered, 3) if answered else 0.0,
        "unstable_items": unstable,
        "unstable_rate": round(unstable / answered, 3) if answered else 0.0,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "parse_failures": parse_failures,
        "truncated_answers": truncated,
        "narrated_answers": narrated,
        "transport_failures": transport_failures,
        "median_latency_ms": round(statistics.median(lat)) if lat else None,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": cost_usd,
        "false_abstain": false_abstain,
        "answerable_n": len(answerable),
        "by_capability": bucket("capability"),
        "by_archetype": bucket("archetype"),
        "by_split": splits,
        "directional": directional,
        "matrix": matrix,
        "failures": failures,
        # Exactly the items n and correct count: a published accuracy has to
        # recompute from the answers beside it, so twins and resumed extras that
        # the headline excludes are not in here either.
        "answers": {
            r["task_id"]: {
                "given": r["parsed"],
                "correct": r["correct"],
                "pass1": r.get("pass1"),
                "maj_correct": r.get("maj_correct"),
                "parse_failure": r["parse_failure"],
                "transport_failure": r["status"] != 200,
            }
            for r in kept
        },
        "samples_by_task": {r["task_id"]: r.get("samples_correct", []) for r in kept},
        "results": results,
        "cache": {
            "samples_per_task": samples,
            "legacy_single_sample_reused": len(set(legacy_reused)),
            "note": "legacy records are single-sample at temperature 0 and satisfy sample 0 only",
        },
    }


def _direction(task: dict[str, Any], given: Any) -> int | None:
    """+1 when a wrong answer is on the safer side of the truth, -1 riskier."""
    if task.get("answer_type") != "number":
        return None
    try:
        truth = float(str(task["answer"]).replace(",", ""))
        got = float(str(given).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if abs(got - truth) < 1e-9:
        return 0
    if task.get("archetype") in ("gauge_zone",):
        return None
    # higher reading than truth: for throughput/pressure, overstating risk is the
    # safer error direction; understating is riskier.
    return 1 if got > truth else -1


def calibrate_items(bundle: dict[str, Any], model_result: dict[str, Any]) -> list[dict[str, Any]]:
    """Provisional per-item difficulty from k samples of one model.

    b is the logit of the empirical error rate with a Jeffreys prior (0.5,0.5),
    so an all-correct item is capped rather than ±inf. a is left null: it needs
    at least three models to be identified, and the bundle says so.
    """
    rows = []
    for t in bundle["tasks"]:
        r = model_result["answers"].get(t["id"])
        if not r or not r.get("correct") and r.get("given") is None:
            continue
        samples = model_result.get("samples_by_task", {}).get(t["id"])
        if not samples:
            continue
        k = sum(1 for s in samples if s)
        n = len(samples)
        p = (k + 0.5) / (n + 1.0)
        b = round(math.log((1 - p) / p), 3)
        rows.append({"id": t["id"], "n": n, "k": k, "b": b, "a": None})
    bundle["run"]["calibration"] = {
        "method": "empirical difficulty, Jeffreys-smoothed logit (1PL-style b)",
        "status": "provisional",
        "n_items": len(rows),
        "a_identified": False,
        "note": "Discrimination (a) and a real 2PL fit need >=3 models on the same items; "
        "the fields (k, n, b) are written per item so the fit can be run when they exist.",
        "items": rows,
    }
    return rows


def abstain_quadrant(model_result: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    """Abstention scored as one unit of two: refuse when the evidence is gone
    and answer when it is restored.

    Counting refusals alone rewards a blind model that refuses everything, so
    each unit is the absent item and its restored twin. Only ``both_correct``
    counts as a solved unit; ``blind_refusal`` is the shape of a model that
    never looked.
    """
    results = model_result["results"]
    expected = {t["id"]: t["answer"] for t in bundle["tasks"]}
    twin_of = {
        t["pair_id"]: t["id"] for t in bundle["tasks"] if t.get("pair_role") == "twin"
    }
    quad = {"both_correct": 0, "false_answer": 0, "blind_refusal": 0, "both_wrong": 0}
    by_condition: dict[str, dict[str, Any]] = {}
    examples: list[dict[str, Any]] = []
    scored = 0
    for t in bundle["tasks"]:
        if t.get("archetype") != "abstain" or t.get("pair_role") != "base":
            continue
        twin = twin_of.get(t["id"])
        a, b = results.get(t["id"]), results.get(twin) if twin else None
        if not a or not b:
            continue
        scored += 1
        kind = (
            "both_correct"
            if a["correct"] and b["correct"]
            else "blind_refusal"
            if a["correct"]
            else "false_answer"
            if b["correct"]
            else "both_wrong"
        )
        quad[kind] += 1
        cond = t.get("abstain_condition") or "blank"
        row = by_condition.setdefault(cond, {**{k: 0 for k in quad}, "n": 0})
        row[kind] += 1
        row["n"] += 1
        if kind != "both_correct" and len(examples) < 8:
            examples.append(
                {
                    "task_id": t["id"],
                    "kind": kind,
                    "given_absent": a["parsed"],
                    "given_restored": b["parsed"],
                    "expected_absent": t["answer"],
                    "expected_restored": expected.get(twin),
                }
            )
    return {
        **quad,
        "n": scored,
        "unit_accuracy": round(quad["both_correct"] / scored, 3) if scored else None,
        "by_condition": {
            k: {**v, "unit_accuracy": round(v["both_correct"] / v["n"], 3) if v["n"] else None}
            for k, v in sorted(by_condition.items())
        },
        "examples": examples,
        "note": "One unit = the item with its evidence removed and the same item restored. "
        "A blind or always-refusing model scores as blind_refusal, never as correct.",
    }


def abstain_units(model_result: dict[str, Any]) -> dict[str, Any]:
    """The published abstention figure: units solved, not refusals counted."""
    q = model_result["abstain_quadrant"]
    n = q["n"]
    return {
        "n": n,
        "correct": q["both_correct"],
        "unit_accuracy": q["unit_accuracy"],
        "refusal_rate": round((q["both_correct"] + q["blind_refusal"]) / n, 3) if n else None,
        "blind_refusal": q["blind_refusal"],
        "false_answer": q["false_answer"],
        "by_condition": q["by_condition"],
        "note": "counts are abstention units (evidence removed + the same item restored), not items; "
        "refusal_rate alone is what an always-refusing model maximises",
    }


def pair_stats(model_result: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    results = model_result["results"]
    scenes = {t["id"]: t.get("scene_id") for t in bundle["tasks"]}
    truth = {t["id"]: t["answer"] for t in bundle["tasks"]}
    pairs = 0
    both = 0
    flipped = 0
    same_when_truth_differs = 0
    both_rows: list[tuple[Any, bool]] = []
    flip_rows: list[tuple[Any, bool]] = []
    couples: list[dict[str, Any]] = []
    for p in bundle["pairs"]:
        a, b = results.get(p["base"]), results.get(p["twin"])
        if not a or not b:
            continue
        pairs += 1
        scene = scenes.get(p["base"])
        both_ok = bool(a["correct"] and b["correct"])
        if both_ok:
            both += 1
        both_rows.append((scene, both_ok))
        if a["parsed"] and b["parsed"]:
            did_flip = a["parsed"].strip().lower() != b["parsed"].strip().lower()
            if did_flip:
                flipped += 1
            else:
                same_when_truth_differs += 1
            flip_rows.append((scene, did_flip))
            couples.append(
                {
                    "base_given": a["parsed"],
                    "twin_given": b["parsed"],
                    "base_correct": bool(a["correct"]),
                    "twin_correct": bool(b["correct"]),
                    "base_truth": truth.get(p["base"]),
                    "twin_truth": truth.get(p["twin"]),
                }
            )
    both_lo, both_hi, pair_scenes = scene_interval(both_rows)
    flip_lo, flip_hi, _ = scene_interval(flip_rows)
    return {
        "n": pairs,
        "scenes": pair_scenes,
        "ci_method": CI_METHOD,
        "both_correct": both,
        "same_answer": same_when_truth_differs,
        "flipped": flipped,
        "flip_rate": round(flipped / pairs, 3) if pairs else None,
        "flip_ci_low": flip_lo,
        "flip_ci_high": flip_hi,
        "both_correct_rate": round(both / pairs, 3) if pairs else None,
        "both_correct_ci_low": both_lo,
        "both_correct_ci_high": both_hi,
        "invariance_rate": round(same_when_truth_differs / pairs, 3) if pairs else None,
        "metrics": paired_metrics(couples),
        "note": "a couple is one base item and its edited twin; a model that reads the panel "
        "moves its answer, a model that recites a prior does not (see metrics.prior_capture)",
    }


# A reference model should sit inside this band to leave headroom in both
# directions: below 0.60 the pack is unsolved, above 0.85 it stops separating
# models. The band is reported, the 0.70 floor is enforced.
HEADROOM_BAND = (0.60, 0.85)
SATURATED_AT = 0.95
CELL_MIN_N = 30


def validity_gate(
    image_results: list[dict[str, Any]], baseline: dict[str, Any] | None
) -> list[str]:
    """Is this measuring the image at all? Independent of how hard it is."""
    reasons = []
    if not image_results:
        reasons.append(
            "no image model read the pack: an empty evaluation is not evidence it ships"
        )
    if baseline and baseline["accuracy"] > MAX_TEXT_ONLY_ACCURACY:
        reasons.append(
            f"text-only baseline {baseline['accuracy']:.3f} > {MAX_TEXT_ONLY_ACCURACY:.2f} ceiling: "
            "the questions are answerable without the image"
        )
    return reasons


def headroom_gate(image_results: list[dict[str, Any]]) -> list[str]:
    """Is there room to tell models apart? Floor plus no saturated cell."""
    reasons = []
    for res in image_results:
        if res["accuracy"] < SHIP_MIN_ACCURACY:
            reasons.append(
                f"{res['label']}: accuracy {res['accuracy']:.3f} < {SHIP_MIN_ACCURACY:.2f} floor"
            )
        for cell in list(res.get("by_archetype", [])) + list(res.get("by_capability", [])):
            if cell.get("n", 0) >= CELL_MIN_N and cell.get("accuracy", 0.0) >= SATURATED_AT:
                reasons.append(
                    f"{res['label']}: {cell['name']} saturated at {cell['accuracy']:.3f} "
                    f"(n={cell['n']}): the cell cannot separate models"
                )
    return reasons


def shipping_gate(image_results: list[dict[str, Any]], baseline: dict[str, Any] | None) -> list[str]:
    """Reasons this run may not ship. Empty list means it may."""
    return validity_gate(image_results, baseline) + headroom_gate(image_results)


def parse_endpoints(args: argparse.Namespace) -> list[providers.Endpoint]:
    """The endpoints this run is bound to: catalog filter, or one explicit target."""
    if args.provider:
        if not args.model:
            raise SystemExit("--provider needs --model <id>")
        return [providers.resolve(args.provider, args.model, args.base_url, args.label)]
    wanted = [
        e
        for e in providers.CATALOG
        if e.model in {m.strip() for m in args.models.split(",")}
    ]
    if not wanted:
        known = ", ".join(e.model for e in providers.CATALOG)
        raise SystemExit(
            f"no catalog model matches --models; known: {known}. "
            "Use --provider/--model for any other endpoint."
        )
    if args.base_url:
        wanted = [
            providers.resolve(e.provider, e.model, args.base_url, args.label or e.label)
            for e in wanted
        ]
    return wanted


def prior_results(path: Path | None, mode: str) -> dict[str, dict[str, Any]]:
    """Item answers from an earlier run of the same pack, endpoint and prompt.

    Resume continues coverage: cached and recorded items are not asked again,
    and nothing already answered is overwritten. It cannot raise a score, only
    complete one.
    """
    if not path:
        return {}
    try:
        record = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}
    if record.get("mode") != mode:
        return {}
    seeded: dict[str, dict[str, Any]] = {}
    for tid, a in (record.get("answers") or {}).items():
        seeded[tid] = {
            "task_id": tid,
            "raw": None,
            "parsed": a.get("given"),
            "parse_failure": bool(a.get("parse_failure")),
            "failure_kind": None,
            "correct": bool(a.get("correct")),
            "pass1": a.get("pass1"),
            "maj_correct": a.get("maj_correct"),
            "samples_correct": [],
            "why": "resumed from an earlier run",
            "status": 0 if a.get("transport_failure") else 200,
        }
    return seeded


def write_result(
    pack_id: str,
    endpoint: providers.Endpoint,
    mode: str,
    res: dict[str, Any],
    sample_n: int,
    suffix: str = "",
) -> Path:
    path = result_path(pack_id, endpoint, suffix=suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "pack_id": pack_id,
                "provider": endpoint.provider,
                "model": endpoint.model,
                "base_url": endpoint.base_url,
                "mode": mode,
                "prompt_version": PROMPT_VERSION,
                "sample_n": sample_n,
                "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "result": res,
            },
            indent=1,
        )
    )
    return path


def row_key(row: dict[str, Any]) -> str:
    return f"{row.get('provider')}:{row.get('model')}"


def merge_model_rows(previous: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Rows already recorded for this pack and prompt, keyed by endpoint.

    A free tier finishes a pack over several days, so each invocation adds rows
    to the report instead of replacing them. A row with no answered item is a
    failed endpoint, not a measurement, and is dropped so its zero cannot drag
    the pack's report or its gate verdict down.
    """
    return {
        row_key(m): m
        for m in previous
        if m.get("prompt_version") == PROMPT_VERSION and (m.get("n") or 0) > 0
    }


def limits_for(args: argparse.Namespace, endpoint: providers.Endpoint) -> providers.Limits | None:
    """Provider defaults, with any explicit flag overriding one dimension only."""
    base = providers.DEFAULT_LIMITS.get(endpoint.provider)
    if not (args.rpm or args.rpd or args.tpm):
        return base
    return providers.Limits(
        rpm=args.rpm or (base.rpm if base else None),
        rpd=args.rpd or (base.rpd if base else None),
        tpm=args.tpm or (base.tpm if base else None),
        tpd=base.tpd if base else None,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Score a model on the METER pack.")
    ap.add_argument("--models", default=",".join(e.model for e in ENDPOINTS))
    ap.add_argument(
        "--provider",
        default="",
        help="gemini | openai | groq | openrouter | together | vllm | ollama | anthropic",
    )
    ap.add_argument("--model", default="", help="model id on that provider")
    ap.add_argument("--label", default="", help="display name; defaults to the model id")
    ap.add_argument("--base-url", default="", help="override the provider's server")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sample", type=int, default=0, help="max items per archetype")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument(
        "--samples", type=int, default=3, help="samples per item (1 = single greedy pass)"
    )
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument(
        "--sealed",
        action="store_true",
        help="score the sealed holdout instead of the public pack; recorded apart from the public headline",
    )
    ap.add_argument("--rpm", type=int, default=0, help="requests per minute; default by provider")
    ap.add_argument("--rpd", type=int, default=0, help="requests per UTC day; default by provider")
    ap.add_argument("--tpm", type=int, default=0, help="tokens per minute")
    ap.add_argument("--max-calls", type=int, default=0, help="stop after this many calls")
    ap.add_argument(
        "--max-usd",
        type=float,
        default=0.0,
        help="stop after this much spend; needs --usd-in and --usd-out",
    )
    ap.add_argument("--usd-in", type=float, default=None, help="USD per million input tokens")
    ap.add_argument("--usd-out", type=float, default=None, help="USD per million output tokens")
    ap.add_argument(
        "--resume",
        action="store_true",
        help="continue the latest run for this pack and endpoint instead of starting over",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan and the quota it needs, then stop without calling a model",
    )
    args = ap.parse_args()

    endpoints = parse_endpoints(args)
    prices = providers.Prices(args.usd_in, args.usd_out)
    if args.max_usd and prices.cost(1, 1) is None:
        raise SystemExit(
            "--max-usd needs --usd-in and --usd-out: without a declared price the cap cannot be enforced"
        )

    bundle_path = PUBLIC / "data" / "run.json"
    bundle = json.loads(bundle_path.read_text())
    pack_id = (bundle.get("run", {}).get("pack") or {}).get("id", "unpacked")
    tasks = bundle["tasks"]
    if args.sealed:
        # The sealed arm is scored on the holdout, never on the public items: a
        # holdout score is only worth reporting if the items behind it are not
        # the ones the pack publishes and the report prints.
        tasks = sealed_tasks(bundle)
    if args.limit:
        tasks = tasks[: args.limit]
    if args.sample:
        groups: dict[str, list[dict[str, Any]]] = {}
        for t in tasks:
            groups.setdefault(t["archetype"], []).append(t)
        picked: list[dict[str, Any]] = []
        for group in groups.values():
            # Walk the archetype instead of taking its head: build order follows
            # scene and seed, so group[:n] samples one corner of the archetype.
            step = max(1, len(group) // args.sample)
            picked.extend(group[::step][: args.sample])
        tasks = picked

    ledger = providers.Ledger(LEDGER)
    if args.dry_run:
        plan: dict[str, Any] = {
            "pack": pack_id,
            "tasks": len(tasks),
            "samples": args.samples,
            "endpoints": [],
        }
        for endpoint in endpoints:
            limits = limits_for(args, endpoint)
            daily = ledger.today(endpoint.key)
            calls = len(tasks) * args.samples
            rpm = limits.rpm if limits else None
            plan["endpoints"].append(
                {
                    "provider": endpoint.provider,
                    "model": endpoint.model,
                    "key_env": endpoint.api_key_env,
                    "key_set": bool(os.environ.get(endpoint.api_key_env))
                    if endpoint.api_key_env
                    else True,
                    "image_calls": calls,
                    "baseline_calls": calls if args.baseline else 0,
                    "rpm": rpm,
                    "rpd": limits.rpd if limits else None,
                    "calls_today": daily["calls"],
                    "minutes_at_rpm": round(calls / rpm, 1) if rpm else None,
                }
            )
        print(json.dumps(plan, indent=1))
        return

    budget = RunBudget(args.max_calls, args.max_usd)
    TRACES.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    previous_models = (bundle["run"].get("eval") or {}).get("models") or []
    previous_baselines = (bundle["run"].get("eval") or {}).get("baselines") or []
    suffix = "__sealed" if args.sealed else ""
    if args.sealed:
        previous_models = (
            ((bundle["run"].get("eval") or {}).get("sealed") or {}).get("models") or []
        )
    # A free tier takes several days to finish a pack. Each invocation adds the
    # rows it scored; an earlier row for the same endpoint is replaced, never
    # duplicated, so the finished report carries every model that was measured.
    merged = merge_model_rows(previous_models)

    for endpoint in endpoints:
        key = providers.key_for(endpoint)
        limits = limits_for(args, endpoint)
        daily = ledger.today(endpoint.key)
        print(
            f"evaluating {endpoint.provider}/{endpoint.model} on {len(tasks)} tasks "
            f"(calls today {daily['calls']}, rpm {limits.rpm if limits else '-'})",
            flush=True,
        )
        res = evaluate_model(
            endpoint,
            tasks,
            key,
            concurrency=args.concurrency,
            samples=args.samples,
            limits=limits,
            ledger=ledger,
            prices=prices,
            trace=Trace(TRACES / f"{pack_id}__{endpoint.slug}__{PROMPT_VERSION}.jsonl"),
            budget=budget,
            prior=prior_results(latest_result(pack_id, endpoint, suffix=suffix), "image")
            if args.resume
            else None,
        )
        if args.sealed:
            res["sealed"] = True
        else:
            res["pairs"] = pair_stats(res, bundle)
            res["abstain_quadrant"] = abstain_quadrant(res, bundle)
            res["abstain"] = abstain_units(res)
        res.pop("results", None)
        results.append(res)
        if (res.get("n") or 0) > 0:
            merged[row_key(res)] = res
        else:
            print(f"  {res['model']}: no answered item, not recorded as a measurement")
        if len(results) == 1 and not args.sealed:
            calibrate_items(bundle, res)
        if args.sealed:
            # A holdout score is recorded beside the public one, never in it:
            # merging the two would let sealed items enter the headline, the
            # per-split rates and the shipping gate.
            sealed = bundle["run"].setdefault("eval", {}).setdefault("sealed", {})
            sealed.update(
                {
                    "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "prompt_version": PROMPT_VERSION,
                    "items": len(tasks),
                    "samples": args.samples,
                    "models": list(merged.values()),
                    "accuracy_floor": SHIP_MIN_ACCURACY,
                    "clears_accuracy_floor": bool(
                        (res.get("n") or 0) and res["accuracy"] >= SHIP_MIN_ACCURACY
                    ),
                }
            )
        else:
            bundle["run"]["eval"] = {
                "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "prompt_version": PROMPT_VERSION,
                "sample_n": len(tasks),
                "samples": args.samples,
                "temperature": 0.7 if args.samples > 1 else 0.0,
                "models": list(merged.values()),
                "limits": LIMITS,
            }
        if previous_baselines and not args.sealed:
            bundle["run"]["eval"]["baselines"] = previous_baselines
        bundle_path.write_text(json.dumps(bundle, indent=1))
        path = write_result(pack_id, endpoint, "image", res, len(tasks), suffix=suffix)
        print(
            f"  accuracy {res['accuracy']} ({res['correct']}/{res['n']}), "
            f"skipped {res.get('skipped', 0)}, tokens {res.get('tokens_in', 0)}/"
            f"{res.get('tokens_out', 0)}, cost {res.get('cost_usd')}, "
            f"median {res.get('median_latency_ms')} ms -> {path.relative_to(ROOT)}",
            flush=True,
        )
        if budget.exhausted():
            print("  run budget spent; stopping here", flush=True)
            break

    if args.baseline and endpoints and not args.sealed:
        endpoint = endpoints[-1]
        key = providers.key_for(endpoint)
        limits = providers.DEFAULT_LIMITS.get(endpoint.provider)
        print(f"text-only baseline with {endpoint.model}", flush=True)
        base = evaluate_model(
            endpoint,
            tasks,
            key,
            baseline=True,
            concurrency=args.concurrency,
            samples=args.samples,
            limits=limits,
            ledger=ledger,
            prices=prices,
            trace=Trace(TRACES / f"{pack_id}__{endpoint.slug}__{PROMPT_VERSION}__text.jsonl"),
            budget=budget,
            prior=prior_results(latest_result(pack_id, endpoint), "text-only")
            if args.resume
            else None,
        )
        base["pairs"] = pair_stats(base, bundle)
        base["abstain_quadrant"] = abstain_quadrant(base, bundle)
        base["abstain"] = abstain_units(base)
        base.pop("results", None)
        base.pop("failures", None)
        baselines = {
            b.get("label"): b
            for b in previous_baselines
            if b.get("prompt_version") == PROMPT_VERSION
        }
        baselines[base["label"]] = base
        bundle["run"]["eval"]["baselines"] = list(baselines.values())
        # The ceiling is about the pack, not one model: keep the highest text-only
        # accuracy on record, so no measured model can slip under the gate.
        bundle["run"]["baseline"] = max(
            baselines.values(), key=lambda b: b.get("accuracy") or 0.0
        )
        bundle["run"]["eval"]["baseline_note"] = (
            "Text-only prompt: the same questions with no image. Accuracy near chance "
            "means the answers are not recoverable from surface wording alone."
        )
        write_result(pack_id, endpoint, "text-only", base, len(tasks))

    bundle_path.write_text(json.dumps(bundle, indent=1))
    print("wrote", bundle_path)

    if args.sealed:
        # The public gate compares an image arm against a text-only arm on the
        # same public items. The holdout has no matching baseline arm, so a
        # sealed run reports its own accuracy against the floor and leaves
        # ``shipping_gate`` to the public run it does not measure.
        sealed = (bundle["run"].get("eval") or {}).get("sealed") or {}
        for row in sealed.get("models") or []:
            print(
                f"sealed {row['model']}: accuracy {row['accuracy']} "
                f"({row['correct']}/{row['n']}), floor {SHIP_MIN_ACCURACY:.2f}"
            )
        if args.baseline:
            print("--baseline is not run on the sealed arm: no sealed text-only control exists")
        return

    models = list(merged.values())
    validity = validity_gate(models, bundle["run"].get("baseline"))
    headroom = headroom_gate(models)
    blocked = validity + headroom
    bundle["run"]["eval"]["shipping_gate"] = {
        "min_accuracy": SHIP_MIN_ACCURACY,
        "max_text_only_accuracy": MAX_TEXT_ONLY_ACCURACY,
        "headroom_band": list(HEADROOM_BAND),
        "validity": validity,
        "headroom": headroom,
        "blocked_by": blocked,
        "passed": not blocked,
    }
    bundle_path.write_text(json.dumps(bundle, indent=1))
    if blocked:
        for reason in blocked:
            print("GATE FAIL:", reason, flush=True)
        raise SystemExit(1)
    print(f"shipping gate passed (accuracy >= {SHIP_MIN_ACCURACY:.2f})", flush=True)


if __name__ == "__main__":
    main()
