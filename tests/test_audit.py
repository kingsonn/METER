"""Step 5: the audit key is not served, and grading names the weaker judge."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from worker.eval.answers import grade
from worker.audit import AUDIT_COLUMNS, audit_ceiling, audit_sheet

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


def test_a_key_from_an_earlier_pack_is_refused_not_graded(tmp_path) -> None:
    """A stale key graded the finished sheet to nothing and reported a null
    ceiling, which reads like a finished audit. A mismatch is an error."""
    public = tmp_path / "public"
    secret = tmp_path / "secret"
    audit_sheet(bundle(), public, n=6, seed=3, key_dir=secret)
    sheet = public / "audit-sheet.csv"
    key_path = secret / "audit-key.json"
    doc = json.loads(key_path.read_text())
    doc["items"].pop(sorted(doc["items"])[0])
    key_path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="predates this pack"):
        audit_ceiling(sheet, key_path)


def test_a_bare_pump_letter_reads_as_the_label() -> None:
    """A judge who writes "B" has read PUMP-B. Only that pump carries the letter."""
    task = next(
        t
        for t in bundle()["tasks"]
        if t["answer_type"] == "label" and t["answer"].startswith("PUMP-")
    )
    letter = task["answer"].split("-")[-1]
    assert grade(task, letter)[0]
    assert grade(task, task["answer"])[0]
    other = next(c for c in "ABCDEF" if c != letter)
    assert not grade(task, other)[0]
    assert not grade(task, "purple")[0]


def test_the_served_sheet_states_the_abstain_convention() -> None:
    payload = json.loads((ROOT / "public/data/audit/audit-sheet.json").read_text())
    assert any("undetermined" in line for line in payload["protocol"])


def test_the_bundle_carries_the_graded_audit() -> None:
    grade = bundle()["run"]["audit"].get("grade")
    assert grade, "the shipped pack has not been audited"
    accuracies = [v["accuracy"] for v in grade["per_judge"].values()]
    assert grade["human_ceiling"] == min(accuracies)
    assert sum(grade["causes"].values()) == len(grade["disagreements"])
    assert all(
        d["cause"] in {"protocol", "reading", "off-format", "contested"}
        for d in grade["disagreements"]
    )
    assert len(grade["sheet"]["sha256"]) == 64
