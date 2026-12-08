"""Invariants the audit verified by hand, kept as regression checks.

A failing check here means the published bundle or the oracle boundary moved.
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from worker.cli import SCENE_HASH_SIZE, SCENE_MAX_DISTANCE, _scene_identity_keys
from worker.eval.run import (
    ANSWER_FORMAT,
    INSTRUCTION,
    MAX_TEXT_ONLY_ACCURACY,
    SHIP_MIN_ACCURACY,
    shipping_gate,
)
from worker.eval.answers import failure_kind, parse_response
from worker.gates.admission import answer_cap, check_legibility
from worker.render.scene import _luminance, contrast_ratio, render
from worker.tasks.compile import abstain_unit
from worker.verify.dedupe import dhash, hamming
from worker.world.spec import generate_spec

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
    # The cap has one rule (worker/gates/admission.answer_cap): 45% share, never
    # stricter than an even split of the available answers. Checking a copy of
    # the formula here let the two drift apart; use the production function.
    by_arch: dict[str, list[dict]] = {}
    for t in RUN["tasks"]:
        if t["archetype"] != "abstain":
            by_arch.setdefault(t["archetype"], []).append(t)
    for arch, items in by_arch.items():
        answers = [t["answer"] for t in items]
        # the bundle is JSON, the production function takes Task objects
        cap = answer_cap([SimpleNamespace(answer=a) for a in answers])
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


def test_eval_numbers_recompute_from_recorded_answers() -> None:
    """Validity: the recorded accuracy is the one the recorded answers give.

    This says nothing about whether the pack is good enough to ship. The floor is
    pinned in test_shipping_gate_thresholds_and_logic, and the verdict the bundle
    publishes is checked against its own evidence in
    test_shipping_gate_verdict_matches_the_evidence.
    """
    ev = RUN["run"].get("eval")
    if not ev or not ev.get("models"):
        # Step 7 fills run.eval. Until then the bundle must publish no accuracy at
        # all: a number without answers behind it is the thing this test forbids.
        assert not ev, "an unevaluated bundle published a partial evaluation record"
        return
    published = {t["id"] for t in RUN["tasks"]}
    scored = {
        t["id"]
        for t in RUN["tasks"]
        if t.get("pair_role") != "twin" or t["archetype"] == "abstain"
    }
    for res in ev["models"]:
        answers = res["answers"]
        assert answers, "evaluation recorded no answers"
        assert set(answers) <= published, sorted(set(answers) - published)[:3]
        assert set(answers) <= scored, sorted(set(answers) - scored)[:3]
        measured = [a for a in answers.values() if not a.get("transport_failure")]
        assert res["n"] == len(measured), (res["model"], res["n"], len(measured))
        assert res["correct"] == sum(1 for a in measured if a["correct"]), res["correct"]
        assert res["accuracy"] == round(res["correct"] / res["n"], 3), (
            res["accuracy"],
            res["correct"],
            res["n"],
        )


def test_shipping_gate_verdict_matches_the_evidence() -> None:
    """A blocked pack must not read as shipped, and a pass must not hide a breach."""
    ev = RUN["run"].get("eval")
    if not ev or not ev.get("models"):
        # No model has read the pack yet: it must carry no verdict either way, and
        # the gate itself has to call an empty evaluation a reason not to ship.
        assert not (ev or {}).get("shipping_gate"), "an unevaluated pack published a verdict"
        assert shipping_gate([], RUN["run"].get("baseline")), "an empty evaluation passed"
        return
    baseline = RUN["run"].get("baseline")
    reasons = shipping_gate(ev["models"], baseline)
    recorded = ev["shipping_gate"]
    assert recorded["blocked_by"] == reasons, (recorded["blocked_by"], reasons)
    assert recorded["passed"] is (not reasons), recorded
    for res in ev["models"]:
        if res["accuracy"] < SHIP_MIN_ACCURACY:
            assert any(res["label"] in r for r in reasons), (res["label"], reasons)
    if baseline and baseline.get("n") and baseline["accuracy"] > MAX_TEXT_ONLY_ACCURACY:
        assert any("text-only" in r for r in reasons), reasons


def test_shipping_gate_thresholds_and_logic() -> None:
    """The floor is 0.70 and the ceiling 0.20, enforced at the boundary.

    The measured run sits below the floor. That is headroom, not a reason to move
    the bar: lowering SHIP_MIN_ACCURACY to make this suite green is the failure
    this test exists to catch.
    """
    assert SHIP_MIN_ACCURACY == 0.70, SHIP_MIN_ACCURACY
    assert MAX_TEXT_ONLY_ACCURACY == 0.20, MAX_TEXT_ONLY_ACCURACY
    assert shipping_gate([{"label": "m", "accuracy": 0.70}], {"accuracy": 0.20}) == []
    assert shipping_gate([{"label": "m", "accuracy": 0.70}], None) == []
    below = shipping_gate([{"label": "m", "accuracy": 0.699}], {"accuracy": 0.20})
    assert len(below) == 1 and "0.70 floor" in below[0], below
    above = shipping_gate([{"label": "m", "accuracy": 0.90}], {"accuracy": 0.201})
    assert len(above) == 1 and "answerable without the image" in above[0], above
    both = shipping_gate([{"label": "a", "accuracy": 0.10}], {"accuracy": 0.50})
    assert len(both) == 2 and any("a:" in r for r in both) and any("text-only" in r for r in both), both


def test_published_gate_records_the_pinned_thresholds() -> None:
    ev = RUN["run"].get("eval")
    if not ev or not ev.get("shipping_gate"):
        assert not ev, "a gate-less evaluation record was published anyway"
        return
    gate = ev["shipping_gate"]
    assert gate["min_accuracy"] == SHIP_MIN_ACCURACY, gate
    assert gate["max_text_only_accuracy"] == MAX_TEXT_ONLY_ACCURACY, gate


def test_a_pack_with_no_evaluation_is_blocked_not_shipped() -> None:
    """Absence of evidence must read as blocked. Step 7 fills run.eval.

    An empty result list used to produce no reasons at all, so a pack no model had
    ever read passed the gate. The published bundle is unevaluated until step 7, so
    it must carry no passing verdict either.
    """
    assert shipping_gate([], None), "an evaluation with no models passed the gate"
    assert shipping_gate([], {"accuracy": 0.0}), "an evaluation with no models passed the gate"
    ev = RUN["run"].get("eval")
    if not ev or not ev.get("models"):
        assert not (ev or {}).get("shipping_gate", {}).get("passed"), "an unevaluated pack claims to ship"


def test_a_reply_that_never_commits_is_a_formatting_failure() -> None:
    """run-08 line_peak went 0/10 on replies like this one, which stop mid-sentence.

    The cap cut the narration before the answer object formed, so nothing here is
    evidence about what the model could see. It must be reported as truncated, not
    as a wrong reading of the chart.
    """
    truncated = (
        "The user wants the peak of FLOW-A. Looking at the log axis:\n"
        " * the 1st point is above 252.5\n * the 9th point is also above 252.5.\n    *"
    )
    text, failed = parse_response(truncated)
    assert failed and text is None
    assert failure_kind(truncated, text, "MAX_TOKENS") == "truncated"
    assert failure_kind(truncated, text, "STOP") == "narrated"
    assert failure_kind(None, None, None) == "transport"


def test_a_reply_that_commits_on_its_last_line_is_parsed() -> None:
    assert parse_response("The bars reach 90, 45 and 30.\n\n90") == ("90", False)
    assert parse_response('{"answer": "80"}') == ("80", False)
    assert parse_response("80") == ("80", False)


def test_prompt_states_the_answer_format_it_grades_on() -> None:
    prompt = INSTRUCTION.format(question="What is the peak?", format=ANSWER_FORMAT["number"])
    assert "one number with no units" in prompt
    assert '{"answer"' in prompt
    assert "Answer format:" in prompt


def test_scene_identity_is_the_base_clean_render() -> None:
    """Derived renders never stand in for a scene, so they cannot condemn one."""
    stub = SimpleNamespace
    candidates = [
        (stub(id="base", image_key="8000", pair_role="base", variant="clean", archetype="bar_read"), None),
        (stub(id="plain", image_key="8001", pair_role=None, variant="clean", archetype="line_peak"), None),
        (stub(id="twin", image_key="8000-t", pair_role="twin", variant="clean", archetype="bar_read"), None),
        (stub(id="ood", image_key="8000-ood", pair_role="ood_clone", variant="downscale", archetype="bar_read"), None),
        (stub(id="absent", image_key="8000-absent", pair_role="base", variant="clean", archetype="abstain"), None),
        (stub(id="restored", image_key="8000-absent-t", pair_role="twin", variant="clean", archetype="abstain_restored"), None),
        (stub(id="dropped", image_key="8002", pair_role="base", variant="clean", archetype="bar_read"), None),
    ]
    assert _scene_identity_keys(candidates, drop={"dropped"}) == {"8000", "8001"}


def test_scene_hash_separates_a_layout_family_from_a_repeat() -> None:
    """8x8 called 8003 and 8188 the same image; at the enforced size they are not.

    Those two differ in every bar, series and alarm (measured 19 bits apart), while
    re-rendering one spec is distance 0. The gate must sit between them.
    """
    first = dhash(render(generate_spec(8003))[0], size=SCENE_HASH_SIZE)
    again = dhash(render(generate_spec(8003))[0], size=SCENE_HASH_SIZE)
    other = dhash(render(generate_spec(8188))[0], size=SCENE_HASH_SIZE)
    assert hamming(first, again) == 0
    assert hamming(first, other) > SCENE_MAX_DISTANCE, hamming(first, other)
    assert SCENE_HASH_SIZE == 16 and SCENE_MAX_DISTANCE < 17


def test_abstention_badge_clears_the_contrast_floor() -> None:
    """The CRIT badge is 11px primary text, so it needs 4.5:1 on its panel."""
    found = None
    for seed in range(8000, 8020):
        try:
            base, _base_task, _twin, _twin_task = abstain_unit(generate_spec(seed), seed, "contradiction")
        except ValueError:
            continue
        png, manifest = render(base)
        badges = [e for e in manifest["elements"] if e["kind"] == "text" and "CRIT" in e.get("text", "")]
        if badges:
            found = (seed, png, manifest, badges[0])
            break
    assert found, "no contradiction unit rendered a CRIT badge"
    seed, png, manifest, badge = found
    assert badge["contrast"] >= 4.5, (seed, badge["contrast"])
    assert check_legibility(manifest, SimpleNamespace(archetype="alarm_count")).passed, seed
    image = Image.open(io.BytesIO(png)).convert("RGB")
    x0, y0, x1, y1 = (int(v) for v in badge["rect"])
    crop = image.crop((max(0, x0 - 2), max(0, y0 - 2), x1 + 2, y1 + 2))
    colours = [c[1] for c in crop.getcolors(1 << 20)]
    hexes = ["#%02X%02X%02X" % c for c in colours]
    lightest = max(hexes, key=_luminance)
    darkest = min(hexes, key=_luminance)
    assert contrast_ratio(lightest, darkest) >= 4.5, (lightest, darkest)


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


def test_the_depth_matrix_splits_each_capability_by_the_depth_it_was_scored_at() -> None:
    """The report's capability x depth table needs a depth on every cell.

    Without it every lookup in the heat table missed and the panel rendered as
    dashes while the answers behind it were fine. Each depth row must also add up
    to the capability figure it came from, so the split cannot invent items.
    """
    ev = RUN["run"].get("eval")
    if not ev or not ev.get("models"):
        return
    tasks = {t["id"]: t for t in RUN["tasks"]}
    for res in ev["models"]:
        cells = res["matrix"]
        assert cells, "the evaluation recorded no matrix cells"
        expected: dict[tuple[str, int], tuple[int, int]] = {}
        for tid, answer in res["answers"].items():
            if answer.get("transport_failure"):
                continue
            task = tasks[tid]
            key = (task["capability"], int(task.get("depth") or 1))
            n, ok = expected.get(key, (0, 0))
            expected[key] = (n + 1, ok + int(bool(answer["correct"])))
        for cell in cells:
            assert isinstance(cell.get("depth"), int), (cell["capability"], cell)
        assert {(c["capability"], c["depth"]) for c in cells} == set(expected)
        for cell in cells:
            assert (cell["n"], cell["correct"]) == expected[(cell["capability"], cell["depth"])], (
                cell["capability"],
                cell["depth"],
            )
        for cap in res["by_capability"]:
            parts = [c for c in cells if c["capability"] == cap["name"]]
            assert sum(c["n"] for c in parts) == cap["n"], cap["name"]
            assert sum(c["correct"] for c in parts) == cap["correct"], cap["name"]
