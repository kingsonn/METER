"""The counts in the prose are the counts in the bundle, or the test says where they drifted."""
from __future__ import annotations

import json
import re
from pathlib import Path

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


def test_the_readme_headline_counts_are_the_bundle_counts() -> None:
    data = bundle()
    run = data["run"]
    readme = (ROOT / "README.md").read_text()
    match = re.search(
        r"\*\*(\d[\d,]*) items\*\* across \*\*(\d[\d,]*) dashboard images\*\*, "
        r"\*\*(\d[\d,]*) minimal-edit twin pairs\*\*",
        readme,
    )
    assert match, "README headline no longer states items, scenes and twin pairs"
    items, scenes, pairs = (int(g.replace(",", "")) for g in match.groups())
    assert items == len(data["tasks"])
    assert scenes == run["scenes"]["n"]
    assert pairs == run["pairs"]
    assert run["pack"]["id"] in readme
    match = re.search(r"\| admitted \| ([\d,]+) \| ([\d,]+) \|", readme)
    assert match, "README funnel no longer states the admitted count"
    assert int(match.group(2).replace(",", "")) == len(data["tasks"])


def test_the_case_list_count_matches_the_bundle() -> None:
    data = bundle()
    cases = len(data["tasks"])
    lines = (ROOT / "evals" / "meter-eval.jsonl").read_text().strip().splitlines()
    assert len(lines) == cases
    readme = (ROOT / "README.md").read_text()
    assert "`evals/meter-eval.jsonl`" in readme, "README no longer names the case list"
    assert f"{cases:,}" in readme, "README no longer states the case count"


def test_the_dataset_card_names_the_shipped_pack_and_gate() -> None:
    data = bundle()
    card = (ROOT / "DATASET_CARD.md").read_text()
    assert data["run"]["pack"]["id"] in card
    assert "0.70" in card and "0.20" in card
