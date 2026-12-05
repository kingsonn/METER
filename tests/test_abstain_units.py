"""Abstention is four conditions, each scored as one unit of two.

Reads the shipped bundle, so run `python3 -m worker.cli build` first: the
suite's pack test fails anyway when the bundle and the generator disagree.
"""
from __future__ import annotations

import json
from pathlib import Path

from worker.eval.run import abstain_quadrant

ROOT = Path(__file__).resolve().parents[1]
RUN = json.loads((ROOT / "public/data/run.json").read_text())
BASE = [t for t in RUN["tasks"] if t["archetype"] == "abstain"]
TWIN = {t["pair_id"]: t for t in RUN["tasks"] if t["archetype"] == "abstain_restored"}


def _score(base_correct: bool, twin_correct: bool) -> dict:
    results = {}
    for b in BASE:
        t = TWIN[b["id"]]
        results[b["id"]] = {"correct": base_correct, "parsed": "undetermined", "status": 200}
        results[t["id"]] = {"correct": twin_correct, "parsed": "whatever", "status": 200}
    return abstain_quadrant({"results": results}, {"tasks": RUN["tasks"]})


def test_every_condition_ships_with_its_restored_twin():
    conditions = {t["abstain_condition"] for t in BASE}
    assert conditions == {"blank", "occluded", "field_absent", "contradiction"}, conditions
    assert 2 * len(BASE) >= 160, len(BASE)
    for b in BASE:
        t = TWIN.get(b["id"])
        assert t is not None, b["id"]
        assert b["answer"] == "undetermined"
        assert b["answer_type"] == "abstain"
        assert t["answer"] not in ("", "undetermined"), t["id"]
        assert t["answer_type"] != "abstain"


def test_a_blind_model_scores_no_units():
    q = _score(base_correct=True, twin_correct=False)
    assert q["n"] == len(BASE)
    assert q["both_correct"] == 0
    assert q["blind_refusal"] == len(BASE)
    assert q["unit_accuracy"] == 0.0


def test_answering_everything_scores_no_units_either():
    q = _score(base_correct=False, twin_correct=True)
    assert q["both_correct"] == 0
    assert q["false_answer"] == len(BASE)


def test_a_sighted_model_scores_every_unit_and_conditions_are_kept_apart():
    q = _score(base_correct=True, twin_correct=True)
    assert q["both_correct"] == q["n"] == len(BASE)
    assert q["unit_accuracy"] == 1.0
    assert set(q["by_condition"]) == {"blank", "occluded", "field_absent", "contradiction"}
    assert sum(c["n"] for c in q["by_condition"].values()) == q["n"]
