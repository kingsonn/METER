"""Step 5: the audit key is not served, and grading names the weaker judge."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from worker.verify.dedupe import AUDIT_COLUMNS, audit_ceiling, audit_sheet

ROOT = Path(__file__).resolve().parents[1]


def bundle() -> dict:
    return json.loads((ROOT / "public/data/run.json").read_text())


def test_the_key_is_written_outside_the_served_directory(tmp_path) -> None:
    public = tmp_path / "public"
    secret = tmp_path / "secret"
    info = audit_sheet(bundle(), public, n=6, seed=3, key_dir=secret)
    assert info["n"] == 6
    assert (secret / "audit-key.json").exists()
    assert not list(public.glob("*key*"))
    assert info["key"].endswith("audit-key.json")


def test_the_shipped_sheet_is_the_one_the_generator_seals_today(tmp_path) -> None:
    """Regression: the served sheet and the sealed key drifted apart (10 run-07
    ids against 30 run-08 rows), so a finished audit graded against nothing.

    The key is generated, never committed; the sheet is shipped. So the check
    re-derives the key from the shipped pack and compares the sets.
    """
    served = json.loads((ROOT / "public/data/audit/audit-sheet.json").read_text())["items"]
    assert served, "no audit sheet is shipped"
    info = audit_sheet(bundle(), tmp_path / "public", key_dir=tmp_path / "secret")
    sealed = json.loads((tmp_path / "secret/audit-key.json").read_text())["items"]
    sheet_ids = sorted(item["id"] for item in served)
    assert sheet_ids == sorted(sealed), "the shipped sheet is not the one this pack seals"
    published = {t["id"] for t in bundle()["tasks"] if t.get("pair_role") != "twin"}
    assert set(sheet_ids) <= published, "the audit sheet names an item the shipped pack dropped"
    assert bundle()["run"]["audit"]["n"] == len(sheet_ids) == info["n"]


def test_the_sheet_carries_no_answer(tmp_path) -> None:
    public = tmp_path / "public"
    audit_sheet(bundle(), public, n=6, seed=3, key_dir=tmp_path / "secret")
    rows = list(csv.DictReader((public / "audit-sheet.csv").open(newline="")))
    assert rows and all(row["answer_key_hidden"] == "" for row in rows)
    assert all(row["judge_answer_1"] == "" and row["judge_answer_2"] == "" for row in rows)
    payload = json.loads((public / "audit-sheet.json").read_text())
    assert payload["items"]
    assert all("answer" not in item and "tolerance" not in item for item in payload["items"])


def test_grading_reports_the_weaker_judge_as_the_ceiling(tmp_path) -> None:
    public = tmp_path / "public"
    secret = tmp_path / "secret"
    audit_sheet(bundle(), public, n=4, seed=3, key_dir=secret)
    sheet = public / "audit-sheet.csv"
    key_path = secret / "audit-key.json"
    key = json.loads(key_path.read_text())["items"]
    rows = list(csv.DictReader(sheet.open(newline="")))
    for index, row in enumerate(rows):
        truth = key[row["item_id"]]["answer"]
        row["judge_answer_1"] = truth
        row["judge_answer_2"] = "zzz" if index == 0 else truth
    with sheet.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=AUDIT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    grade = audit_ceiling(sheet, key_path)
    assert grade["per_judge"]["judge_answer_1"]["accuracy"] == 1.0
    assert grade["per_judge"]["judge_answer_2"]["accuracy"] == 0.75
    assert grade["human_ceiling"] == 0.75
    assert grade["judged"] == 4
