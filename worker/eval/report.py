"""Turn per-item results into the published score row.

One implementation for both paths: a live run (``worker.eval.run``) and an
offline predictions file (``worker.grade``) go through ``score`` here, so a
model scored by handing METER a file of answers is measured exactly the way
one scored by being called over HTTP. Anything that only the live run knows —
latency, tokens, cost, which cache it reused — arrives as arguments rather
than being read from a transport.
"""
from __future__ import annotations

import statistics
from typing import Any, Iterable, Sequence

from worker.eval.stats import METHOD as CI_METHOD
from worker.eval.stats import interval as scene_interval


def direction(task: dict[str, Any], given: Any) -> int | None:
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


def headline_rows(tasks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The items the headline counts.

    Twins are the paired panel, not the headline. A couple is measured by its
    flip rate; letting both halves into the accuracy double-weights every edited
    item and makes the number move with how many twins were sampled. The abstain
    unit is a base plus its restored twin scored as one unit, so it stays in.
    """
    return [t for t in tasks if t.get("pair_role") != "twin" or t["archetype"] == "abstain"]


def score(
    tasks: Sequence[dict[str, Any]],
    results: dict[str, dict[str, Any]],
    *,
    model: str,
    label: str,
    provider: str,
    prompt_version: str,
    base_url: str | None = None,
    mode: str = "image",
    samples: int = 1,
    legacy_reused: Iterable[str] = (),
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The score row for one model over one pack.

    ``results`` maps task id to the record the grader built for it; only
    ``correct``, ``parsed``, ``raw``, ``status``, ``why`` and the sample fields
    are read, so an offline grader can leave transport fields out.
    """
    baseline = mode == "text-only"
    scored = headline_rows(tasks)
    kept = [results[t["id"]] for t in scored]
    total = len(scored)
    answered = sum(1 for r in kept if r.get("status") == 200)
    skipped = sum(1 for r in kept if r.get("skipped"))
    transport_failures = total - answered - skipped
    correct = sum(1 for r in kept if r.get("correct"))
    pass1 = sum(r.get("pass1", 0.0) for r in kept) / max(answered, 1)
    maj_correct = sum(1 for r in kept if r.get("maj_correct"))
    unstable = sum(
        1 for r in kept if 0.0 < sum(r.get("samples_correct") or [0]) < len(r.get("samples_correct") or [0])
    )
    parse_failures = sum(1 for r in kept if r.get("parse_failure") and r.get("status") == 200)
    truncated = sum(1 for r in kept if r.get("failure_kind") == "truncated")
    narrated = sum(1 for r in kept if r.get("failure_kind") == "narrated")
    lat = [r["latency_ms"] for r in kept if r.get("latency_ms")]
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

    cells: dict[tuple[str, int], list[tuple[str | int | None, bool]]] = {}
    for t in scored:
        depth = int(t.get("depth") or 1)
        cells.setdefault((t["capability"], depth), []).append(
            (t.get("scene_id"), results[t["id"]]["correct"])
        )
    matrix = []
    for (cap, depth), rows in sorted(cells.items()):
        ok = sum(1 for _, correct_ in rows if correct_)
        lo, hi, scenes = scene_interval(rows)
        matrix.append(
            {
                "capability": cap,
                "depth": depth,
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
        delta = direction(t, r["parsed"])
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

    answerable = [results[t["id"]] for t in scored if t["archetype"] != "abstain"]
    false_abstain = sum(
        1
        for t in scored
        if t["archetype"] != "abstain"
        and results[t["id"]]["parsed"]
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

    row = {
        "model": model,
        "label": label + (" (text-only)" if baseline else ""),
        "provider": provider,
        "prompt_version": prompt_version,
        "base_url": base_url,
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
                "transport_failure": r.get("status") != 200,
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
    if extra:
        row.update(extra)
    return row
