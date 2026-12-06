"""The blind audit: a human slice of the pack, and how it is scored.

The sheet, the sealed key and the grading live here rather than in
``worker/verify/dedupe.py`` because that file is inside the pack fingerprint
(``worker/pack.py``): it decides which scenes are duplicates and therefore which
pixels exist. Audit tooling does not make pixels, so changing it must not mint a
new pack id. The selection itself still comes from ``dedupe.audit_sheet`` so
there is one deterministic draw per pack; this module adds the answering
convention, the Tier-A flag the grader needs, and the verdict.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

from worker.eval.paired import normalise
from worker.verify.dedupe import audit_sheet as _draw_sheet

AUDIT_COLUMNS = [
    "item_id",
    "question",
    "image",
    "answer_key_hidden",
    "judge_answer_1",
    "judge_answer_2",
    "agree_yes_no",
    "notes",
]

PROTOCOL = [
    "Answer from the image as drawn. If the panel or value a question needs is not on "
    "the dashboard, write 'undetermined' — never infer it from what is missing.",
    "Zone questions (nominal / warning / critical) need the gauge's coloured bands; a "
    "bare needle without bands is 'undetermined'.",
    "Numbers: the value the chart shows, to the nearest 5 where the scale allows.",
    "Pumps: 'PUMP-C' or just 'C'.",
]


def _sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _rel(path: Path | str) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def audit_sheet(
    bundle: dict[str, Any],
    out_dir: Path,
    n: int = 30,
    seed: int = 11,
    key_dir: Path | None = None,
) -> dict[str, Any]:
    """Draw the sheet and seal the key, then state the convention in both."""
    info = _draw_sheet(bundle, out_dir, n=n, seed=seed, key_dir=key_dir)
    key_path = Path(info["key"])
    doc = json.loads(key_path.read_text())
    tasks = {t["id"]: t for t in bundle["tasks"]}
    for item_id, record in doc["items"].items():
        record["tier_a"] = tasks.get(item_id, {}).get("tier_a")
    doc["protocol"] = PROTOCOL
    key_path.write_text(json.dumps(doc, indent=1))
    served_path = out_dir / "audit-sheet.json"
    served = json.loads(served_path.read_text())
    served["protocol"] = PROTOCOL
    served_path.write_text(json.dumps(served, indent=1))
    return info


def audit_ceiling(sheet_path: Path | str, key_path: Path | str) -> dict[str, Any]:
    """Score a completed sheet against the key, two judges independently.

    The human ceiling is the lower of the two judges' accuracies: if a person
    reading the dashboard cannot reach the answer the pack calls true, the item
    is wrong for a model too. The output is aggregate plus per-item verdicts, so
    it can be published; the key itself never is.

    A key that does not seal every row is refused. A key from an earlier pack
    silently graded nothing and reported a null ceiling, which is worse than an
    error: it looks like a finished audit.
    """
    from worker.eval.answers import grade

    key = json.loads(Path(key_path).read_text())["items"]
    with Path(sheet_path).open(newline="") as fh:
        rows = [row for row in csv.DictReader(fh) if row.get("item_id")]
    unsealed = [row["item_id"] for row in rows if row["item_id"] not in key]
    if unsealed:
        raise ValueError(
            f"the key seals {len(key)} items and grades {len(rows) - len(unsealed)} of the "
            f"{len(rows)} rows in {Path(sheet_path).name}; {unsealed[0]} is unsealed. The key "
            "predates this pack: rebuild (`python3 -m worker.cli build`) so it seals the "
            "shipped sheet."
        )
    cols = ("judge_answer_1", "judge_answer_2")
    tally: dict[str, dict[str, int]] = {col: {"n": 0, "correct": 0} for col in cols}
    agree: list[bool] = []
    causes: dict[str, int] = {}
    contested: list[str] = []
    disagreements: list[dict[str, Any]] = []
    for row in rows:
        truth = key[row["item_id"]]
        given = {col: normalise(row.get(col)) for col in cols}
        ok: dict[str, bool | None] = {}
        for col in cols:
            if not given[col]:
                ok[col] = None
                continue
            ok[col] = grade(truth, row[col])[0]
            tally[col]["n"] += 1
            tally[col]["correct"] += int(ok[col])
        if given[cols[0]] and given[cols[1]]:
            agree.append(given[cols[0]] == given[cols[1]])
        if ok[cols[0]] or ok[cols[1]]:
            continue
        cause = _cause(truth, row, cols)
        causes[cause] = causes.get(cause, 0) + 1
        if cause == "contested":
            contested.append(row["item_id"])
        disagreements.append(
            {
                "id": row["item_id"],
                "archetype": truth.get("archetype"),
                "answer_type": truth.get("answer_type"),
                "judge_ok": [ok[col] for col in cols],
                "cause": cause,
            }
        )
    per_judge = {
        col: {
            "n": v["n"],
            "correct": v["correct"],
            "accuracy": round(v["correct"] / v["n"], 3) if v["n"] else None,
        }
        for col, v in tally.items()
    }
    scored = [v["accuracy"] for v in per_judge.values() if v["accuracy"] is not None]
    return {
        "n_items": len(rows),
        "judged": sum(1 for r in rows if normalise(r.get("judge_answer_1"))),
        "agreement": round(sum(agree) / len(agree), 3) if agree else None,
        "per_judge": per_judge,
        "human_ceiling": round(min(scored), 3) if scored else None,
        "causes": dict(sorted(causes.items())),
        "contested": contested,
        "disagreements": disagreements,
        "sheet": {"name": Path(sheet_path).name, "sha256": _sha256(sheet_path)},
        "graded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def _cause(truth: dict[str, Any], row: dict[str, str], cols: tuple[str, ...]) -> str:
    """Why a miss happened, coarse enough to publish without the key.

    ``contested`` is an item whose own Tier-A pixel cross-check called it
    unreadable: the judge is not the thing that failed, the item is.
    ``protocol`` is a definite answer to a question the image cannot answer —
    the sheet's instructions, not the reading, are the fix.
    ``off-format`` is an answer with no number where a number was asked.
    """
    if truth.get("tier_a") == "unreadable":
        return "contested"
    if truth.get("answer_type") == "abstain":
        return "protocol"
    if truth.get("answer_type") == "number" and not any(
        re.search(r"\d", row.get(col) or "") for col in cols
    ):
        return "off-format"
    return "reading"
