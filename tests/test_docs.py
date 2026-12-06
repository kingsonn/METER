"""The counts in the prose are the counts in the bundle, or the test says where they drifted."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def bundle() -> dict:
    return json.loads((ROOT / "public" / "data" / "run.json").read_text())


def numbers(text: str) -> set[str]:
    """Every number in the text, comma grouping removed so 2,502 matches 2502."""
    return {m.replace(",", "") for m in re.findall(r"\d[\d,]*", text)}


def test_readme_holdout_size_matches_the_sealed_index() -> None:
    """The README's sealed count is the bundle's; the index must agree with it.

    The sealed index carries the answers and is kept out of git, so CI reads the
    count from the published bundle and only cross-checks the index where a pack
    build left one.
    """
    sealed = bundle()["run"]["holdout"]["n_items"]
    readme = (ROOT / "README.md").read_text()
    match = re.search(r"sealed (\d[\d,]*) items", readme)
    assert match, "README no longer states the sealed item count"
    assert int(match.group(1).replace(",", "")) == sealed

    index_path = ROOT / "worker" / "holdout" / "index.json"
    if index_path.exists():
        assert len(json.loads(index_path.read_text())["items"]) == sealed


def test_plan_publishes_the_bundle_counts() -> None:
    plan = ROOT / "PLAN.md"
    if not plan.exists():
        pytest.skip("PLAN.md is a local planning log and is kept out of git")
    data = bundle()
    run = data["run"]
    plan = plan.read_text()
    match = re.search(r"\*\*([\d,]+) admitted\*\*", plan)
    assert match, "PLAN.md no longer states the admitted count"
    assert int(match.group(1).replace(",", "")) == len(data["tasks"])
    assert str(run["pairs"]) in plan
    assert run["pack"]["id"] in plan


def test_the_case_list_count_matches_the_bundle() -> None:
    data = bundle()
    plan = ROOT / "PLAN.md"
    if plan.exists():
        match = re.search(r"the eval set, ([\d,]+) cases", plan.read_text())
        assert match, "PLAN.md no longer states the eval-set size"
        assert int(match.group(1).replace(",", "")) == len(data["tasks"])
    lines = (ROOT / "evals" / "meter-eval.jsonl").read_text().strip().splitlines()
    assert len(lines) == len(data["tasks"])


def test_the_dataset_card_names_the_shipped_pack_and_gate() -> None:
    data = bundle()
    card = (ROOT / "DATASET_CARD.md").read_text()
    assert data["run"]["pack"]["id"] in card
    assert "0.70" in card and "0.20" in card
