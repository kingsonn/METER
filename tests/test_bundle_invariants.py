"""Invariants the audit verified by hand, kept as regression checks.

A failing check here means the published bundle or the oracle boundary moved.
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = json.loads((ROOT / "public" / "data" / "run.json").read_text())


def test_bundle_loads() -> None:
    assert len(RUN["tasks"]) == RUN["run"]["admitted"] > 0
    assert len(RUN["pairs"]) == RUN["run"]["pairs"] > 0


def test_every_task_carries_agreeing_provenance() -> None:
    required = {"constructed", "oracle", "delta", "agrees"}
    for task in RUN["tasks"]:
        prov = task["provenance"]
        assert required <= set(prov), task["id"]
        assert prov["agrees"] is True, task["id"]


def test_every_published_pair_is_complete() -> None:
    by_id = {t["id"]: t for t in RUN["tasks"]}
    for pair in RUN["pairs"]:
        assert by_id[pair["base"]]["pair_role"] == "base", pair["base"]
        assert by_id[pair["twin"]]["pair_role"] == "twin", pair["twin"]


def test_every_twin_label_has_a_pair_record() -> None:
    twins = {t["id"] for t in RUN["tasks"] if t.get("pair_role") == "twin"}
    assert twins == {p["twin"] for p in RUN["pairs"]}


def test_no_task_is_its_own_pair_partner() -> None:
    assert [t["id"] for t in RUN["tasks"] if t.get("pair_id") == t["id"] and t.get("pair_role") == "twin"] == []


def test_every_published_image_exists() -> None:
    missing = [
        t["image"]
        for t in RUN["tasks"]
        if not (ROOT / "public" / t["image"].lstrip("/")).exists()
    ]
    assert missing == [], missing[:5]


def test_seven_gates_are_present() -> None:
    assert [g["id"] for g in RUN["gates"]] == ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]
    assert sum(g["rejected"] for g in RUN["gates"]) > 0


def test_reject_log_reports_its_own_truncation() -> None:
    run = RUN["run"]
    assert run["rejected_published"] == len(RUN["rejected"])
    assert run["rejected_total"] >= run["rejected_published"] > 0


def test_reject_counts_reconcile() -> None:
    run = RUN["run"]
    assert sum(g["rejected"] for g in RUN["gates"]) == run["rejected_total"]
    assert run["candidates"] - run["admitted"] == run["rejected_total"]


def test_every_gate_with_rejects_appears_in_the_published_log() -> None:
    logged = {r["gate"] for r in RUN["rejected"]}
    assert {g["id"] for g in RUN["gates"] if g["rejected"] > 0} == logged


def test_duplicates_report_recognises_published_pairs() -> None:
    dup = RUN["run"]["duplicates"]
    assert dup is not None
    assert dup["published_pairs"] > 0, "pairs and image stems are in different namespaces"
    assert dup["published_pairs"] + dup["not_published_pairs"] == dup["n"]


def test_no_answer_exceeds_the_cap_on_the_shipped_set() -> None:
    by_arch: dict[str, list[str]] = {}
    for t in RUN["tasks"]:
        if t["archetype"] != "abstain":
            by_arch.setdefault(t["archetype"], []).append(t["answer"])
    for arch, answers in by_arch.items():
        cap = max(2, int(len(answers) * 0.45))
        top = max(answers.count(a) for a in set(answers))
        assert top <= cap, f"{arch}: {top}/{len(answers)} is over the cap of {cap}"


def test_tier_a_summary_describes_the_shipped_set() -> None:
    summary = RUN["run"]["tier_a"]
    statuses = [t["tier_a"] for t in RUN["tasks"]]
    assert summary["agree"] == statuses.count("agree")
    assert summary["differs"] == statuses.count("differs")
    assert summary["compared"] == summary["agree"] + summary["differs"]
    assert summary["admitted"] == len(RUN["tasks"])
    assert 0.0 <= summary["coverage"] <= 1.0


def test_holdout_has_no_near_duplicate_of_published_images() -> None:
    holdout = RUN["run"]["holdout"]
    assert holdout["max_hamming"] == 3
    assert holdout["overlap"] == 0, holdout["overlap"]


def test_constructive_side_does_not_import_the_verifier() -> None:
    source = (ROOT / "worker" / "tasks" / "compile.py").read_text()
    modules = {a or b for a, b in re.findall(r"^from (worker[\w.]*) import|^import (worker[\w.]*)", source, re.M)}
    assert not [m for m in modules if m.startswith(("worker.verify", "worker.gates"))], modules


def test_oracle_reads_pixels_not_spec() -> None:
    source = (ROOT / "worker" / "verify" / "oracles.py").read_text()
    signature = re.search(r"def oracle_answer\((.*?)\)", source, re.S).group(1)
    assert "png" in signature and "spec" not in signature


def test_eval_recomputes_and_passes_the_shipping_gate() -> None:
    def arm(name: str) -> tuple[int, int]:
        calls = [
            json.loads(Path(f).read_text())
            for f in glob.glob(str(ROOT / "worker" / ".cache" / "eval" / f"*_{name}_*.json"))
        ]
        return sum(1 for c in calls if c.get("correct")), len(calls)

    correct, scored = arm("image")
    baseline_correct, baseline_scored = arm("text")
    assert scored and baseline_scored
    assert correct / scored >= 0.70, correct / scored
    assert baseline_correct / baseline_scored <= 0.20, baseline_correct / baseline_scored


def test_generation_is_deterministic_across_processes(tmp_path: Path) -> None:
    """Two interpreters with different hash seeds must build the same bundle."""
    built: list[tuple[list[str], list[tuple[str, str]]]] = []
    for index, hash_seed in enumerate(("1", "2")):
        out = tmp_path / f"bundle-{index}.json"
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        subprocess.run(
            [
                sys.executable, "-m", "worker.cli", "build",
                "--run-id", f"det{index}", "--specs", "3", "--seed", "7",
                "--out", str(out), "--images-dir", str(tmp_path / f"img{index}"),
            ],
            cwd=ROOT, env=env, check=True, capture_output=True,
        )
        bundle = json.loads(out.read_text())
        built.append(
            (
                [t["id"] for t in bundle["tasks"]],
                sorted((p["base"], p["twin"]) for p in bundle["pairs"]),
            )
        )
    assert built[0][0] == built[1][0]
    assert built[0][1] == built[1][1]
