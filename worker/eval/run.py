"""Evaluate multimodal models on the run bundle.

Calls Gemini's generateContent endpoint directly (the connected Anthropic app
only accepts free-text instructions and cannot carry image bytes). Every call
is cached by (model, task, prompt version); parse failures are recorded apart
from wrong answers.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from worker.eval.answers import grade, parse_response

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "public"
CACHE = ROOT / "worker" / ".cache" / "eval"
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
PROMPT_VERSION = "v3"

LIMITS = [
    "Only Google multimodal models were reachable from this workspace: Groq's catalog here serves no vision model, the connected Anthropic app accepts free-text instructions only, and Gemini 3.1 Pro returned HTTP 429 at setup.",
    "Provider-side 5xx and rate limits are retried; any call that still fails is counted as a parse/transport failure, never as a wrong answer by itself.",
    "Scores are one response per task at temperature 0. No repeated sampling, so no seed-variance estimate is reported.",
]

MODELS = [
    {"id": "gemma-4-26b-a4b-it", "label": "Gemma 4 26B A4B", "provider": "Google"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite", "provider": "Google"},
]

INSTRUCTION = """You are auditing a control-room dashboard screenshot for a reliability team.
Answer the question using only what is visible in the image.
Reply with one JSON object and no other text: {{"answer": "<short answer>"}}
If the image does not contain enough information to answer, set answer to "cannot determine".
Do not narrate, explain, or add fields.

Question: {question}"""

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


def _post(url: str, payload: dict[str, Any], timeout: int = 150) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def call_gemini(model: str, key: str, prompt: str, image_b64: str | None) -> tuple[str, float, int]:
    parts: list[dict[str, Any]] = [{"text": prompt}]
    if image_b64:
        parts.append({"inline_data": {"mime_type": "image/png", "data": image_b64}})
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 400,
            "responseMimeType": "application/json",
        },
    }
    url = API.format(model=model, key=key)
    delay = 3.0
    last: Exception | None = None
    for attempt in range(6):
        t0 = time.time()
        try:
            data = _post(url, payload)
            text = ""
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    if "text" in part:
                        text += part["text"]
            return text.strip(), (time.time() - t0) * 1000, 200
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:400]
            last = RuntimeError(f"HTTP {exc.code}: {body}")
            if exc.code in (429, 500, 502, 503, 504):
                time.sleep(delay)
                delay = min(30.0, delay * 1.8)
                continue
            raise last
        except Exception as exc:  # noqa: BLE001 - network variety
            last = exc
            time.sleep(delay)
            delay = min(30.0, delay * 1.8)
    raise RuntimeError(f"failed after retries: {last}")


def evaluate_model(
    model: dict[str, str],
    tasks: list[dict[str, Any]],
    key: str,
    *,
    baseline: bool = False,
    concurrency: int = 4,
) -> dict[str, Any]:
    CACHE.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, Any]] = {}

    def work(task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        cache_key = f"{model['id']}|{'text' if baseline else 'image'}|{PROMPT_VERSION}|{task['id']}"
        cache_file = CACHE / (re.sub(r"[^a-zA-Z0-9._-]", "_", cache_key) + ".json")
        if cache_file.exists():
            return task["id"], json.loads(cache_file.read_text())
        prompt = (BASELINE_INSTRUCTION if baseline else INSTRUCTION).format(question=task["question"])
        image_b64 = None
        if not baseline:
            img_path = PUBLIC / task["image"].lstrip("/")
            image_b64 = base64.b64encode(img_path.read_bytes()).decode()
        try:
            raw, ms, status = call_gemini(model["id"], key, prompt, image_b64)
            parsed, parse_fail = parse_response(raw)
            correct, why = grade(task, parsed) if parsed else (False, "no parseable answer")
            rec = {
                "task_id": task["id"],
                "raw": raw,
                "parsed": parsed,
                "parse_failure": parse_fail,
                "correct": correct and not parse_fail,
                "why": why,
                "latency_ms": round(ms),
                "status": status,
            }
        except Exception as exc:  # noqa: BLE001
            rec = {
                "task_id": task["id"],
                "raw": None,
                "parsed": None,
                "parse_failure": True,
                "correct": False,
                "why": f"call failed: {exc}",
                "latency_ms": None,
                "status": 0,
            }
        if rec["status"] == 200:
            cache_file.write_text(json.dumps(rec))
        return task["id"], rec

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(work, t): t for t in tasks}
        done = 0
        for fut in as_completed(futures):
            tid, rec = fut.result()
            results[tid] = rec
            done += 1
            if done % 25 == 0:
                print(f"  {model['id']}{' (text-only)' if baseline else ''}: {done}/{len(tasks)}", flush=True)

    total = len(tasks)
    answered = sum(1 for r in results.values() if r["status"] == 200)
    transport_failures = total - answered
    correct = sum(1 for r in results.values() if r["correct"])
    parse_failures = sum(1 for r in results.values() if r["parse_failure"] and r["status"] == 200)
    lat = [r["latency_ms"] for r in results.values() if r["latency_ms"]]

    def bucket(field: str) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for t in tasks:
            groups.setdefault(t[field], []).append(results[t["id"]])
        out = []
        for name, rows in sorted(groups.items()):
            ok = sum(1 for r in rows if r["correct"])
            lo, hi = wilson(ok, len(rows))
            out.append(
                {
                    "name": name,
                    "n": len(rows),
                    "correct": ok,
                    "accuracy": round(ok / len(rows), 3),
                    "ci_low": lo,
                    "ci_high": hi,
                }
            )
        return out

    caps = sorted({t["capability"] for t in tasks})
    matrix = []
    for cap in caps:
        for diff in ("easy", "medium", "hard"):
            rows = [results[t["id"]] for t in tasks if t["capability"] == cap and t["difficulty"] == diff]
            if not rows:
                continue
            ok = sum(1 for r in rows if r["correct"])
            lo, hi = wilson(ok, len(rows))
            matrix.append(
                {
                    "capability": cap,
                    "difficulty": diff,
                    "n": len(rows),
                    "correct": ok,
                    "accuracy": round(ok / len(rows), 3),
                    "ci_low": lo,
                    "ci_high": hi,
                }
            )

    abstain_rows = [results[t["id"]] for t in tasks if t["archetype"] == "abstain"]
    answerable = [results[t["id"]] for t in tasks if t["archetype"] != "abstain"]
    false_abstain = sum(
        1 for t in tasks if t["archetype"] != "abstain" and results[t["id"]]["parsed"]
        and "cannot determine" in (results[t["id"]]["parsed"] or "").lower()
    )

    failures = []
    for t in tasks:
        r = results[t["id"]]
        if not r["correct"]:
            failures.append(
                {
                    "task_id": t["id"],
                    "archetype": t["archetype"],
                    "capability": t["capability"],
                    "difficulty": t["difficulty"],
                    "question": t["question"],
                    "expected": t["answer"],
                    "given": r["parsed"],
                    "raw": (r["raw"] or "")[:300],
                    "image": t["image"],
                    "why": r["why"],
                }
            )

    return {
        "model": model["id"],
        "label": model["label"] + (" (text-only)" if baseline else ""),
        "provider": model["provider"],
        "mode": "text-only" if baseline else "image",
        "n": answered,
        "attempted": total,
        "correct": correct,
        "accuracy": round(correct / answered, 3) if answered else 0.0,
        "ci_low": wilson(correct, answered)[0],
        "ci_high": wilson(correct, answered)[1],
        "parse_failures": parse_failures,
        "transport_failures": transport_failures,
        "median_latency_ms": round(statistics.median(lat)) if lat else None,
        "abstain": {
            "n": len([t for t in tasks if t["archetype"] == "abstain"]),
            "correct": sum(1 for r in abstain_rows if r["correct"]),
        },
        "false_abstain": false_abstain,
        "answerable_n": len(answerable),
        "by_capability": bucket("capability"),
        "by_difficulty": bucket("difficulty"),
        "by_archetype": bucket("archetype"),
        "matrix": matrix,
        "failures": failures,
        "results": results,
    }


def pair_stats(model_result: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    results = model_result["results"]
    pairs = 0
    both = 0
    flipped = 0
    same_when_truth_differs = 0
    for p in bundle["pairs"]:
        a, b = results.get(p["base"]), results.get(p["twin"])
        if not a or not b:
            continue
        pairs += 1
        if a["correct"] and b["correct"]:
            both += 1
        if a["parsed"] and b["parsed"]:
            if a["parsed"].strip().lower() == b["parsed"].strip().lower():
                same_when_truth_differs += 1
            else:
                flipped += 1
    return {
        "n": pairs,
        "both_correct": both,
        "same_answer": same_when_truth_differs,
        "flipped": flipped,
        "flip_rate": round(flipped / pairs, 3) if pairs else None,
        "both_correct_rate": round(both / pairs, 3) if pairs else None,
        "invariance_rate": round(same_when_truth_differs / pairs, 3) if pairs else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(m["id"] for m in MODELS))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sample", type=int, default=0, help="max items per archetype")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--baseline", action="store_true")
    args = ap.parse_args()

    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY not set")

    bundle_path = PUBLIC / "data" / "run.json"
    bundle = json.loads(bundle_path.read_text())
    tasks = bundle["tasks"]
    if args.limit:
        tasks = tasks[: args.limit]
    if args.sample:
        groups: dict[str, list[dict[str, Any]]] = {}
        for t in tasks:
            groups.setdefault(t["archetype"], []).append(t)
        picked: list[dict[str, Any]] = []
        for group in groups.values():
            picked.extend(group[: args.sample])
        tasks = picked

    wanted = [m for m in MODELS if m["id"] in args.models.split(",")]
    model_results = []
    for m in wanted:
        print(f"evaluating {m['id']} on {len(tasks)} tasks", flush=True)
        res = evaluate_model(m, tasks, key, concurrency=args.concurrency)
        res["pairs"] = pair_stats(res, bundle)
        res["answers"] = {
            tid: {
                "given": r["parsed"],
                "correct": r["correct"],
                "parse_failure": r["parse_failure"],
                "transport_failure": r["status"] != 200,
            }
            for tid, r in res["results"].items()
        }
        res.pop("results", None)
        model_results.append(res)
        bundle["run"]["eval"] = {
            "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "prompt_version": PROMPT_VERSION,
            "sample_n": len(tasks),
            "models": list(model_results),
            "limits": LIMITS,
        }
        bundle_path.write_text(json.dumps(bundle, indent=1))
        print(f"  accuracy {res['accuracy']} ({res['correct']}/{res['n']})", flush=True)

    bundle["run"]["eval"] = {
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "prompt_version": PROMPT_VERSION,
        "sample_n": len(tasks),
        "models": model_results,
        "limits": LIMITS,
    }

    if args.baseline:
        m = wanted[-1]
        print(f"text-only baseline with {m['id']}", flush=True)
        base = evaluate_model(m, tasks, key, baseline=True, concurrency=args.concurrency)
        base.pop("results", None)
        base.pop("failures", None)
        bundle["run"]["baseline"] = base
        bundle["run"]["eval"]["baseline_note"] = (
            "Text-only prompt: the same questions with no image. Accuracy near chance "
            "means the answers are not recoverable from surface wording alone."
        )

    bundle_path.write_text(json.dumps(bundle, indent=1))
    print("wrote", bundle_path)


if __name__ == "__main__":
    main()
