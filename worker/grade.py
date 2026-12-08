"""Grade a file of predictions against a pack, without calling a model.

A lab that will not hand METER an endpoint can run its own inference and drop
the answers here: one JSONL line per item, ``{"id": ..., "answer": ...}`` or
``{"id": ..., "answers": [...]}`` for k samples. Grading, the scene-clustered
interval and every per-capability row are computed by the same
``worker.eval.report.score`` that a live run uses, so a score from a file and a
score from an endpoint are the same measurement.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from worker.eval import loading, report
from worker.eval.answers import failure_kind, grade as grade_answer, parse_response

ROOT = Path(__file__).resolve().parents[2]


def read_predictions(path: Path | str) -> dict[str, list[str]]:
    """``task id -> raw answers``.

    Two shapes are accepted: JSONL with one object per item, or a single JSON
    object mapping ids to an answer or a list of answers. A bare answer string is
    read as the model's reply and parsed exactly as a live reply would be, so a
    lab that wrote ``"80 bar"`` is not penalised as if it had refused.
    """
    text = Path(path).read_text()
    records: list[dict[str, Any]] = []
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and "predictions" in payload:
            payload = payload["predictions"]
        if isinstance(payload, dict) and ({"id", "answer", "answers"} & set(payload)):
            records = [payload]
        elif isinstance(payload, dict):
            for key, value in payload.items():
                records.append({"id": key, **({"answers": value} if isinstance(value, list) else {"answer": value})})
        elif isinstance(payload, list):
            records = payload
    if not records:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))

    out: dict[str, list[str]] = {}
    for rec in records:
        if not isinstance(rec, dict) or "id" not in rec:
            raise SystemExit(f"prediction without an id: {rec!r}"[:200])
        raw = rec.get("answers")
        if raw is None:
            raw = rec.get("answer", rec.get("response"))
        if raw is None:
            raise SystemExit(f"prediction for {rec['id']} has no answer field")
        raws = [raw] if isinstance(raw, str) else list(raw)
        out[str(rec["id"])] = ["" if r is None else str(r) for r in raws]
    return out


def _reduce(task: dict[str, Any], raws: list[str]) -> dict[str, Any]:
    """The per-item record, reduced exactly as the live runner reduces its samples."""
    parsed_runs = []
    for raw in raws:
        parsed, parse_fail = parse_response(raw)
        correct, why = grade_answer(task, parsed)
        parsed_runs.append(
            {
                "raw": raw,
                "parsed": parsed,
                "parse_failure": parse_fail,
                "failure_kind": failure_kind(raw, parsed, None),
                "correct": correct,
                "why": why,
            }
        )
    answered = [r for r in parsed_runs if not r["parse_failure"] or r["parsed"] is not None]
    votes = [(r["parsed"] or "").strip().lower() for r in answered if r["parsed"]]
    majority = None
    if votes:
        counts: dict[str, int] = {}
        for v in votes:
            counts[v] = counts.get(v, 0) + 1
        majority = max(counts, key=counts.get)
    maj_correct = bool(
        majority is not None and any(r["correct"] for r in answered if (r["parsed"] or "").strip().lower() == majority)
    )
    pass1 = sum(1 for r in answered if r["correct"]) / max(len(answered), 1)
    first = parsed_runs[0]
    return {
        "task_id": task["id"],
        "raw": first["raw"],
        "parsed": first["parsed"],
        "parse_failure": first["parse_failure"],
        "failure_kind": first["failure_kind"],
        "correct": pass1 > 0.5,
        "pass1": round(pass1, 3),
        "maj_correct": maj_correct,
        "agreement": round(max((votes.count(v) for v in set(votes)), default=0) / max(len(votes), 1), 3),
        "samples_correct": [r["correct"] for r in answered],
        "why": first["why"],
        "latency_ms": None,
        "status": 200,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": None,
    }


def results_for(tasks: list[dict[str, Any]], predictions: dict[str, list[str]]) -> dict[str, dict[str, Any]]:
    """One record per task; an item the file does not answer is a transport failure."""
    results: dict[str, dict[str, Any]] = {}
    for task in tasks:
        raws = predictions.get(task["id"])
        if not raws:
            results[task["id"]] = {
                "task_id": task["id"],
                "raw": None,
                "parsed": None,
                "parse_failure": True,
                "failure_kind": "transport",
                "correct": False,
                "why": "no prediction for this id",
                "latency_ms": None,
                "status": 0,
            }
            continue
        results[task["id"]] = _reduce(task, raws)
    return results


def score_file(
    bundle: dict[str, Any],
    predictions: dict[str, list[str]],
    *,
    label: str = "predictions file",
    model: str = "",
    provider: str = "file",
    mode: str = "image",
    samples: int = 0,
    tasks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    tasks = bundle["tasks"] if tasks is None else tasks
    results = results_for(tasks, predictions)
    k = samples or max((len(v) for v in predictions.values()), default=1)
    return report.score(
        tasks,
        results,
        model=model or label,
        label=label,
        provider=provider,
        prompt_version="file",
        mode=mode,
        samples=k,
        extra={
            "graded_from": "predictions file",
            "unanswered": sum(1 for r in results.values() if r["status"] != 200),
        },
    )


def coverage(bundle: dict[str, Any], predictions: dict[str, list[str]]) -> dict[str, Any]:
    """What the file covers, before anything is scored on it."""
    ids = {t["id"] for t in bundle["tasks"]}
    given = set(predictions)
    return {
        "items": len(ids),
        "answered": len(ids & given),
        "unknown_ids": sorted(given - ids)[:20],
        "n_unknown": len(given - ids),
        "missing": sorted(ids - given)[:20],
        "n_missing": len(ids - given),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Grade a predictions file against a METER pack.")
    ap.add_argument("--bundle", default=str(loading.SHIPPED), help="pack directory or bundle JSON")
    ap.add_argument("--predictions", required=True, help="JSONL or JSON of {id, answer|answers}")
    ap.add_argument("--label", default="predictions file", help="name this model in the report")
    ap.add_argument("--model", default="", help="model id behind the file")
    ap.add_argument("--mode", default="image", choices=["image", "text-only"])
    ap.add_argument("--samples", type=int, default=0, help="k samples per item; inferred from the file")
    ap.add_argument("--out", default="", help="write the score row here")
    ap.add_argument("--keep-results", action="store_true", help="include every per-item record")
    args = ap.parse_args()

    bundle, bundle_path = loading.load(args.bundle)
    predictions = read_predictions(args.predictions)
    print(json.dumps(coverage(bundle, predictions), indent=1))
    row = score_file(
        bundle,
        predictions,
        label=args.label,
        model=args.model,
        mode=args.mode,
        samples=args.samples,
    )
    pack_id = (bundle.get("run", {}).get("pack") or {}).get("id", "unpacked")
    row["pack_id"] = pack_id
    # The paired panel and the abstain units are computed from the same row the
    # live runner scores, so a file grade reports them too. Local import: the
    # runner imports this module for its own --predictions path.
    from worker.eval.run import abstain_quadrant, abstain_units, pair_stats

    row["pairs"] = pair_stats(row, bundle)
    row["abstain_quadrant"] = abstain_quadrant(row, bundle)
    row["abstain"] = abstain_units(row)
    if not args.keep_results:
        row.pop("results", None)
    print(
        f"{row['label']}: accuracy {row['accuracy']} ({row['correct']}/{row['n']}), "
        f"CI {row['ci_low']}-{row['ci_high']}, scenes {row['n_scenes']}, "
        f"parse failures {row['parse_failures']}, unanswered {row['unanswered']}, "
        f"pairs {row['pairs']['n']}, abstain units {row['abstain']['n']}"
    )
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(row, indent=1))
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
