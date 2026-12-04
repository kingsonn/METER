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
from pathlib import Path
from typing import Any

from PIL import Image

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


def audit_sheet(bundle: dict[str, Any], out_dir: Path, n: int = 30, seed: int = 11) -> dict[str, Any]:
    """Blind sheet: answers withheld in the CSV, keyed separately by item id.

    Two independent human judges fill the two answer columns. The key file is
    what an auditor compares against; it must not be sent with the sheet.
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
    sheet = out_dir / "audit-sheet.csv"
    key = out_dir / "audit-key.json"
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
                "items": {t["id"]: {"answer": t["answer"], "archetype": t["archetype"], "tolerance": t["tolerance"]} for t in picked},
            },
            indent=1,
        )
    )
    return {"sheet": str(sheet.relative_to(out_dir.parent.parent)), "n": len(picked), "key": str(key.relative_to(out_dir.parent.parent))}
