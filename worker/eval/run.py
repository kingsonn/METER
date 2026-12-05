"""Evaluate multimodal models on the run bundle.

Calls Gemini's generateContent endpoint directly (the connected Anthropic app
only accepts free-text instructions and cannot carry image bytes). Every call
is cached by (model, task, prompt version); parse failures are recorded apart
from wrong answers.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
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

from worker.eval.answers import failure_kind, grade, parse_response
from worker.eval.stats import METHOD as CI_METHOD
from worker.eval.stats import interval as scene_interval

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "public"
CACHE = ROOT / "worker" / ".cache" / "eval"
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
PROMPT_VERSION = "v4"

# Shipping gate for a prompt or bundle change. Calibrated on the run-07 gemma run
# (image 0.774, text-only 0.028): an image model must clear the floor, and the same
# questions with no image must stay near chance, or the wording is leaking the answer.
SHIP_MIN_ACCURACY = 0.70
MAX_TEXT_ONLY_ACCURACY = 0.20

LIMITS = [
    "Only Google multimodal models were reachable from this workspace: Groq's catalog here serves no vision model, the connected Anthropic app accepts free-text instructions only, and Gemini 3.1 Pro returned HTTP 429 at setup.",
    "Provider-side 5xx and rate limits are retried; any call that still fails is counted as a parse/transport failure, never as a wrong answer by itself.",
    "Each item is sampled 3 times at temperature 0.7. pass@1 is the mean over samples, maj@3 is the majority vote, and item variance is the fraction of samples that disagree with each other. Greedy temperature-0 decoding is reported separately where it was run.",
    "Item difficulty is empirical (single-model, k=3) and labelled provisional. A two-parameter IRT fit needs at least three models on the same items; the bundle carries the fields needed for that fit.",
]

MODELS = [
    {"id": "gemma-4-26b-a4b-it", "label": "Gemma 4 26B A4B", "provider": "Google"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite", "provider": "Google"},
]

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


def _post(url: str, payload: dict[str, Any], timeout: int = 150) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def call_gemini(
    model: str, key: str, prompt: str, image_b64: str | None, temperature: float = 0.0
) -> tuple[str, float, int, str | None]:
    parts: list[dict[str, Any]] = [{"text": prompt}]
    if image_b64:
        parts.append({"inline_data": {"mime_type": "image/png", "data": image_b64}})
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            # Reasoning is billed against the same budget as the answer. At 400 the
            # model narrated to the cap and the JSON never formed, which reads as a
            # parse failure; 900 leaves room for the narration and the answer.
            "maxOutputTokens": 900,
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
            candidates = data.get("candidates", [])
            for cand in candidates:
                for part in cand.get("content", {}).get("parts", []):
                    if "text" in part:
                        text += part["text"]
            reason = candidates[0].get("finishReason") if candidates else None
            return text.strip(), (time.time() - t0) * 1000, 200, reason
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
    samples: int = 3,
) -> dict[str, Any]:
    CACHE.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, Any]] = {}
    legacy_reused: list[str] = []

    def one(task: dict[str, Any], s: int) -> dict[str, Any]:
        stem = f"{model['id']}|{'text' if baseline else 'image'}|{PROMPT_VERSION}"
        # Key by the pixels, not the task id: an id survives a rebuild while the
        # image under it changes, so an answer recorded against the old image
        # would silently score the new one.
        img_path = PUBLIC / task["image"].lstrip("/")
        digest = hashlib.sha1(img_path.read_bytes()).hexdigest()[:12] if img_path.exists() else "noimg"
        cache_key = f"{stem}|s{s}|{digest}|{task['id']}"
        cache_file = CACHE / (re.sub(r"[^a-zA-Z0-9._-]", "_", cache_key) + ".json")
        if cache_file.exists():
            return json.loads(cache_file.read_text())
        prompt = (BASELINE_INSTRUCTION if baseline else INSTRUCTION).format(
            question=task["question"],
            format=ANSWER_FORMAT.get(task.get("answer_type", ""), "the shortest exact answer"),
        )
        image_b64 = None
        if not baseline:
            image_b64 = base64.b64encode(img_path.read_bytes()).decode()
        try:
            raw, ms, status, finish_reason = call_gemini(
                model["id"], key, prompt, image_b64, temperature=0.7 if samples > 1 else 0.0
            )
            parsed, parse_fail = parse_response(raw)
            correct, why = grade(task, parsed) if parsed else (False, "no parseable answer")
            rec = {
                "task_id": task["id"],
                "sample": s,
                "raw": raw,
                "parsed": parsed,
                "parse_failure": parse_fail,
                "failure_kind": failure_kind(raw, parsed, finish_reason),
                "finish_reason": finish_reason,
                "correct": correct and not parse_fail,
                "why": why,
                "latency_ms": round(ms),
                "status": status,
            }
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
        if rec["status"] == 200:
            cache_file.write_text(json.dumps(rec))
        return rec

    def work(task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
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
                print(f"  {model['id']}{' (text-only)' if baseline else ''}: {done}/{len(tasks)}", flush=True)

    total = len(tasks)
    answered = sum(1 for r in results.values() if r["status"] == 200)
    transport_failures = total - answered
    correct = sum(1 for r in results.values() if r["correct"])
    pass1 = sum(r.get("pass1", 0.0) for r in results.values()) / max(answered, 1)
    maj_correct = sum(1 for r in results.values() if r.get("maj_correct"))
    unstable = sum(
        1 for r in results.values() if 0.0 < sum(r.get("samples_correct") or [0]) < len(r.get("samples_correct") or [0])
    )
    parse_failures = sum(1 for r in results.values() if r["parse_failure"] and r["status"] == 200)
    truncated = sum(1 for r in results.values() if r.get("failure_kind") == "truncated")
    narrated = sum(1 for r in results.values() if r.get("failure_kind") == "narrated")
    lat = [r["latency_ms"] for r in results.values() if r["latency_ms"]]

    def bucket(field: str) -> list[dict[str, Any]]:
        groups: dict[str, list[tuple[Any, bool]]] = {}
        for t in tasks:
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

    caps = sorted({t["capability"] for t in tasks})
    matrix = []
    for cap in caps:
        rows = [(t.get("scene_id"), results[t["id"]]["correct"]) for t in tasks if t["capability"] == cap]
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
    for t in tasks:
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

    abstain_rows = [results[t["id"]] for t in tasks if t["archetype"] == "abstain"]
    answerable = [results[t["id"]] for t in tasks if t["archetype"] != "abstain"]
    false_abstain = sum(
        1 for t in tasks if t["archetype"] != "abstain" and results[t["id"]]["parsed"]
        and "cannot determine" in (results[t["id"]]["parsed"] or "").lower()
    )

    by_split: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_split.setdefault(t.get("split", "in-distribution"), []).append(results[t["id"]])
    splits = []
    for name, rows in sorted(by_split.items()):
        ok = sum(1 for r in rows if r["correct"])
        lo, hi, scenes = scene_interval(
            [
                (t.get("scene_id"), results[t["id"]]["correct"])
                for t in tasks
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
    for t in tasks:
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
        [(t.get("scene_id"), results[t["id"]]["correct"]) for t in tasks]
    )

    return {
        "model": model["id"],
        "label": model["label"] + (" (text-only)" if baseline else ""),
        "provider": model["provider"],
        "mode": "text-only" if baseline else "image",
        "n": answered,
        "attempted": total,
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
        "false_abstain": false_abstain,
        "answerable_n": len(answerable),
        "by_capability": bucket("capability"),
        "by_archetype": bucket("archetype"),
        "by_split": splits,
        "directional": directional,
        "matrix": matrix,
        "failures": failures,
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
    pairs = 0
    both = 0
    flipped = 0
    same_when_truth_differs = 0
    both_rows: list[tuple[Any, bool]] = []
    flip_rows: list[tuple[Any, bool]] = []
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
    }


def shipping_gate(image_results: list[dict[str, Any]], baseline: dict[str, Any] | None) -> list[str]:
    """Reasons this run may not ship. Empty list means it may."""
    reasons = []
    for res in image_results:
        if res["accuracy"] < SHIP_MIN_ACCURACY:
            reasons.append(
                f"{res['label']}: accuracy {res['accuracy']:.3f} < {SHIP_MIN_ACCURACY:.2f} floor"
            )
    if baseline and baseline["accuracy"] > MAX_TEXT_ONLY_ACCURACY:
        reasons.append(
            f"text-only baseline {baseline['accuracy']:.3f} > {MAX_TEXT_ONLY_ACCURACY:.2f} ceiling: "
            "the questions are answerable without the image"
        )
    return reasons


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(m["id"] for m in MODELS))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sample", type=int, default=0, help="max items per archetype")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--samples", type=int, default=3, help="samples per item (1 = single greedy pass)")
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
        res = evaluate_model(m, tasks, key, concurrency=args.concurrency, samples=args.samples)
        res["pairs"] = pair_stats(res, bundle)
        res["abstain_quadrant"] = abstain_quadrant(res, bundle)
        res["abstain"] = abstain_units(res)
        res["samples_by_task"] = {tid: r.get("samples_correct", []) for tid, r in res["results"].items()}
        res["answers"] = {
            tid: {
                "given": r["parsed"],
                "correct": r["correct"],
                "pass1": r.get("pass1"),
                "maj_correct": r.get("maj_correct"),
                "parse_failure": r["parse_failure"],
                "transport_failure": r["status"] != 200,
            }
            for tid, r in res["results"].items()
        }
        res.pop("results", None)
        model_results.append(res)
        if len(model_results) == 1:
            calibrate_items(bundle, res)
        bundle["run"]["eval"] = {
            "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "prompt_version": PROMPT_VERSION,
            "sample_n": len(tasks),
            "samples": args.samples,
            "temperature": 0.7 if args.samples > 1 else 0.0,
            "models": list(model_results),
            "limits": LIMITS,
        }
        bundle_path.write_text(json.dumps(bundle, indent=1))
        print(f"  accuracy {res['accuracy']} ({res['correct']}/{res['n']})", flush=True)

    bundle["run"]["eval"] = {
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "prompt_version": PROMPT_VERSION,
        "sample_n": len(tasks),
        "samples": args.samples,
        "temperature": 0.7 if args.samples > 1 else 0.0,
        "models": model_results,
        "limits": LIMITS,
    }

    if args.baseline:
        m = wanted[-1]
        print(f"text-only baseline with {m['id']}", flush=True)
        base = evaluate_model(
            m, tasks, key, baseline=True, concurrency=args.concurrency, samples=args.samples
        )
        base["pairs"] = pair_stats(base, bundle)
        base["abstain_quadrant"] = abstain_quadrant(base, bundle)
        base["abstain"] = abstain_units(base)
        base.pop("results", None)
        base.pop("failures", None)
        bundle["run"]["baseline"] = base
        bundle["run"]["eval"]["baseline_note"] = (
            "Text-only prompt: the same questions with no image. Accuracy near chance "
            "means the answers are not recoverable from surface wording alone."
        )

    bundle_path.write_text(json.dumps(bundle, indent=1))
    print("wrote", bundle_path)

    blocked = shipping_gate(model_results, bundle["run"].get("baseline"))
    bundle["run"]["eval"]["shipping_gate"] = {
        "min_accuracy": SHIP_MIN_ACCURACY,
        "max_text_only_accuracy": MAX_TEXT_ONLY_ACCURACY,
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
