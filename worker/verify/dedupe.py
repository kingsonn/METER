"""Perceptual hashing, near-duplicate detection and the blind audit sheet.

A published item set drifts toward its own training set: shuffled seeds can
reproduce the same dashboard twice, and a model that memorised one passes both.
dHash catches that. The audit sheet is the human step this pipeline cannot do
for us: 30 items, answers hidden, one row per judgement.
"""
from __future__ import annotations

import csv
import io
import json
import random
import time
from pathlib import Path
from typing import Any

from PIL import Image

from worker.eval.paired import normalise

ROOT = Path(__file__).resolve().parents[2]
SIZE = 8


def dhash(png: bytes, size: int = SIZE) -> str:
    img = Image.open(io.BytesIO(png)).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(img.getdata())
    bits = []
    for y in range(size):
        row = px[y * (size + 1) : (y + 1) * (size + 1)]
        for x in range(size):
            bits.append("1" if row[x] < row[x + 1] else "0")
    return f"{int(''.join(bits), 2):016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def near_duplicates(index: dict[str, str], threshold: int = 4) -> list[dict[str, Any]]:
    keys = sorted(index)
    out = []
    for i, k in enumerate(keys):
        for k2 in keys[i + 1 :]:
            d = hamming(index[k], index[k2])
            if d <= threshold:
                out.append({"a": k, "b": k2, "distance": d})
    return out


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


def audit_sheet(
    bundle: dict[str, Any],
    out_dir: Path,
    n: int = 30,
    seed: int = 11,
    key_dir: Path | None = None,
) -> dict[str, Any]:
    """Blind sheet: answers withheld in the CSV, keyed separately by item id.

    Two independent human judges fill the two answer columns. The key file is
    what an auditor compares against; it must not be sent with the sheet, and it
    must not sit under public/, where the site would serve it to anyone. Callers
    put it in ``data/audit`` (outside the web root) by passing ``key_dir``.
    """
    tasks = [t for t in bundle["tasks"] if t.get("pair_role") != "twin"]
    rng = random.Random(seed)
    by_arch: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_arch.setdefault(t["archetype"], []).append(t)
    picked: list[dict[str, Any]] = []
    arches = sorted(by_arch)
    while len(picked) < min(n, len(tasks)) and arches:
        for a in list(arches):
            pool = by_arch[a]
            if not pool:
                arches.remove(a)
                continue
            picked.append(pool.pop(rng.randrange(len(pool))))
            if len(picked) >= n:
                break
    picked = picked[:n]
    out_dir.mkdir(parents=True, exist_ok=True)
    secret_dir = Path(key_dir) if key_dir else out_dir
    secret_dir.mkdir(parents=True, exist_ok=True)
    sheet = out_dir / "audit-sheet.csv"
    key = secret_dir / "audit-key.json"
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(AUDIT_COLUMNS)
    for t in picked:
        w.writerow([t["id"], t["question"], t["image"], "", "", "", "", ""])
    sheet.write_text(buf.getvalue())
    key.write_text(
        json.dumps(
            {
                "instructions": "Two judges answer independently from the image only, before reading this file. "
                "Agreement below 98% means the answer convention, not the model, needs fixing first.",
                "items": {
                    t["id"]: {
                        "answer": t["answer"],
                        "archetype": t["archetype"],
                        "tolerance": t["tolerance"],
                        "answer_type": t.get("answer_type"),
                    }
                    for t in picked
                },
            },
            indent=1,
        )
    )
    # What the site shows: questions and images, never the key.
    (out_dir / "audit-sheet.json").write_text(
        json.dumps(
            {
                "instructions": "Two judges answer independently from the image only. "
                "Fill both columns before opening the key.",
                "grading": f"python3 -m worker.cli audit-grade --sheet {_rel(sheet)}",
                "items": [
                    {
                        "id": t["id"],
                        "question": t["question"],
                        "image": t["image"],
                        "archetype": t["archetype"],
                    }
                    for t in picked
                ],
            },
            indent=1,
        )
    )
    return {"sheet": _rel(sheet), "n": len(picked), "key": _rel(key)}


def _rel(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def audit_ceiling(sheet_path: Path | str, key_path: Path | str) -> dict[str, Any]:
    """Score a completed sheet against the key, two judges independently.

    The human ceiling is the lower of the two judges' accuracies: if a person
    reading the dashboard cannot reach the answer the pack calls true, the item
    is wrong for a model too. The output is aggregate only, so it can be
    published; the per-item key never is.
    """
    from worker.eval.answers import grade

    key = json.loads(Path(key_path).read_text())["items"]
    with Path(sheet_path).open(newline="") as fh:
        rows = [row for row in csv.DictReader(fh) if row.get("item_id")]
    judges: dict[str, list[bool]] = {"judge_answer_1": [], "judge_answer_2": []}
    agree: list[bool] = []
    for row in rows:
        truth = key.get(row["item_id"])
        if not truth:
            continue
        answers = [normalise(row.get(col)) for col in judges]
        for col, given in zip(judges, answers):
            if given:
                ok, _why = grade(truth, row[col])
                judges[col].append(ok)
        if answers[0] and answers[1]:
            agree.append(answers[0] == answers[1])
    per_judge = {
        col: {
            "n": len(values),
            "correct": sum(values),
            "accuracy": round(sum(values) / len(values), 3) if values else None,
        }
        for col, values in judges.items()
    }
    scored = [v["accuracy"] for v in per_judge.values() if v["accuracy"] is not None]
    return {
        "n_items": len(rows),
        "judged": sum(1 for r in rows if normalise(r.get("judge_answer_1"))),
        "agreement": round(sum(agree) / len(agree), 3) if agree else None,
        "per_judge": per_judge,
        "human_ceiling": round(min(scored), 3) if scored else None,
        "graded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
