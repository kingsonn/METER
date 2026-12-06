"""The shipped case list is a view of the shipped bundle, not a copy of an old one."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_exporter():
    spec = importlib.util.spec_from_file_location(
        "export_eval", ROOT / "scripts" / "export_eval.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["export_eval"] = module
    spec.loader.exec_module(module)
    return module


def test_the_shipped_case_list_matches_the_bundle() -> None:
    bundle = json.loads((ROOT / "public" / "data" / "run.json").read_text())
    shipped = [
        json.loads(line)
        for line in (ROOT / "evals" / "meter-eval.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert [c["id"] for c in shipped] == [t["id"] for t in bundle["tasks"]]


def test_every_case_carries_the_three_tags_and_the_oracle_answer(tmp_path: Path) -> None:
    exporter = load_exporter()
    bundle = json.loads((ROOT / "public" / "data" / "run.json").read_text())
    out = tmp_path / "cases.jsonl"
    assert exporter.export(bundle, out) == len(bundle["tasks"])
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    by_id = {t["id"]: t for t in bundle["tasks"]}
    for row in rows:
        task = by_id[row["id"]]
        assert {task["archetype"], task["capability"], task["split"]} <= set(row["tags"])
        assert row["expected"] == task["answer"]
        assert row["input"]["image"] == task["image"]
        assert row["pair_id"] == task["pair_id"]
