"""Step 3: the declared pack mix, the annotation-off variant, threshold pairs.

These pin the three things step 3 changes, without building a bundle: the mix is
a declared table drawn from the seed (not an accident of `i % 6 / 9 / 11`), a
value cannot be read off an annotation-off dashboard, and a limit question has a
twin that really crosses the limit in both directions.
"""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path

import pytest

from worker.cli import (
    ANNOTATION_OFF_ARCHETYPES,
    TWIN_PERCENT,
    VARIANT_ITEM_TARGET,
    VARIANT_MIX,
    VARIANT_SCENE_SHARE,
    twin_for,
    variant_for,
)
from worker.gates.admission import DEGRADED_GLYPH_PX, MIN_GLYPH_PX, evaluate, first_failure
from worker.mix import COMPOSITIONAL, SCENE_SLOTS, plan_scene, scene_variation
from worker.render.scene import render
from worker.tasks.compile import compile_tasks
from worker.verify.oracles import oracle_answer
from worker.world.spec import generate_spec

NUMERAL = re.compile(r"\d+(?:\.\d+)?")

# The plan's build is 480 specs with every fifth held out, so 384 published
# scenes. The projection below runs on those seeds, not on a build.
SEEDS = [7000 + i for i in range(480) if i % 5 != 4]


def _scale_texts(manifest):
    return [
        e["text"]
        for e in manifest["elements"]
        if e.get("kind") == "text" and e.get("panel") in ("bars", "line", "gauge")
        and NUMERAL.fullmatch(str(e.get("text", "")).strip())
    ]


def _plans(seeds=SEEDS):
    for seed in seeds:
        variant, _kw, _label = scene_variation(seed)
        yield seed, variant, plan_scene(seed, variant)


def test_the_declared_mix_is_a_table_not_a_sampling_accident():
    assert sum(share for _kind, share in VARIANT_MIX) == VARIANT_SCENE_SHARE
    assert dict(VARIANT_MIX)["annotation-off"] > 0
    # The target is a share of items, set at 30. More than 30 scenes of every
    # 100 carry a variation, because an annotation-off scene asks fewer
    # questions than a clean one; the projection test checks the item share.
    assert VARIANT_ITEM_TARGET == 0.30
    assert VARIANT_SCENE_SHARE > 30
    assert sum(share for _a, share in SCENE_SLOTS) >= 300


def test_variant_for_matches_the_declared_shares():
    counts = collections.Counter(variant_for(9000 + i) for i in range(6000))
    clean = counts.pop(None, 0)
    assert abs(clean / 6000 - (100 - VARIANT_SCENE_SHARE) / 100) < 0.02
    for kind, share in VARIANT_MIX:
        assert 0 < counts[kind], kind
        assert abs(counts[kind] / 6000 - share / 100) < 0.015, (kind, counts[kind])


def test_variant_for_is_a_pure_function_of_the_seed():
    assert [variant_for(s) for s in (8000, 8001, 8002)] == [variant_for(s) for s in (8000, 8001, 8002)]


def test_scene_plan_projection_lands_inside_the_declared_bounds():
    counts = collections.Counter()
    by_variant = collections.Counter()
    total = 0
    compositional = 0
    for _seed, variant, slots in _plans():
        by_variant[variant] += len(slots)
        for archetype, _share in SCENE_SLOTS:
            if archetype in slots:
                counts[archetype] += 1
                total += 1
                compositional += archetype in COMPOSITIONAL
    # the two easiest reads are capped so they cannot become half the pack
    assert counts["bar_read"] <= 150, counts["bar_read"]
    assert counts["gauge_zone"] <= 150, counts["gauge_zone"]
    # ... and every cell is big enough to report a rate with an interval
    for archetype, _share in SCENE_SLOTS:
        assert counts[archetype] >= 100, (archetype, counts[archetype])
    assert 3.0 <= total / len(SEEDS) <= 4.3, total / len(SEEDS)
    assert 0.36 <= compositional / total <= 0.46, compositional / total
    # the variant slice is 30% of the items once every scene is counted
    variant_items = sum(n for kind, n in by_variant.items() if kind)
    assert 0.27 <= variant_items / total <= 0.33, variant_items / total


def test_every_scene_asks_at_least_one_readable_question():
    for seed, _variant, slots in _plans():
        assert slots, seed
        assert any(a in COMPOSITIONAL for a in slots), (seed, slots)
        assert any(a not in COMPOSITIONAL for a in slots), (seed, slots)


def test_annotation_off_scenes_ask_only_ordinal_questions():
    off = [s for s in SEEDS if variant_for(s) == "annotation-off"]
    assert off
    for seed in off:
        variant, kwargs, label = scene_variation(seed)
        assert variant == "annotation-off" and label == "annotation-off"
        assert kwargs == {"annotate": False}
        slots = plan_scene(seed, variant)
        assert set(slots) <= ANNOTATION_OFF_ARCHETYPES, slots
        tasks = compile_tasks(generate_spec(seed), seed, slots=slots)
        assert tasks
        assert {t.archetype for t in tasks} <= ANNOTATION_OFF_ARCHETYPES


def test_annotation_off_draws_no_scale_but_keeps_geometry():
    spec = generate_spec(8013)
    _clean_png, clean = render(spec)
    _plain_png, plain = render(spec, annotate=False)
    assert len(_scale_texts(clean)) >= 4
    assert _scale_texts(plain) == []
    # the panels and their titles are untouched: only the numbers are gone
    assert clean["panels"] == plain["panels"]
    assert plain["annotated"] is False


def test_annotation_off_gate_rejects_a_dashboard_that_still_shows_numbers():
    spec = generate_spec(8013)
    png, numbered = render(spec)
    _p, plain = render(spec, annotate=False)
    slots = plan_scene(8013, "annotation-off")
    task = compile_tasks(spec, 8013, slots=slots)[0]
    marked = task.model_copy(update={"split": "annotation-off"})
    fail = first_failure(evaluate(numbered, marked, oracle_answer(png, numbered, marked), None, None)[0])
    assert fail is not None and fail.gate == "G2" and "numeric label" in fail.detail
    ok = first_failure(evaluate(plain, marked, oracle_answer(png, plain, marked), None, None)[0])
    assert ok is None


def test_annotation_off_still_carries_the_same_truth():
    spec = generate_spec(8013)
    png, plain = render(spec, annotate=False)
    png2, clean = render(spec)
    mine = {
        t.archetype: t.answer
        for t in compile_tasks(spec, 8013, slots=plan_scene(8013, "annotation-off"))
    }
    theirs = {
        t.archetype: oracle_answer(png2, clean, t)
        for t in compile_tasks(spec, 8013, slots=plan_scene(8013, "annotation-off"))
    }
    for arch, answer in theirs.items():
        assert answer == mine[arch]
    assert plain["line"] == clean["line"]


def test_a_degraded_render_is_gated_at_the_declared_degraded_floor():
    """G1 measures the shipped pixels: a downscaled label is under the clean floor."""
    spec = generate_spec(8013)
    png, shrunk = render(spec, degrade_kind="downscale")
    task = compile_tasks(spec, 8013, slots=("gauge_zone",))[0]
    smallest = min(e["font_px"] for e in shrunk["elements"] if e["kind"] == "text")
    assert smallest < MIN_GLYPH_PX, smallest
    result = evaluate(shrunk, task, oracle_answer(png, shrunk, task), None, None)[0]
    fail = first_failure(result)
    assert fail is None, fail
    g1 = next(r for r in result if r.gate == "G1")
    assert "degraded floor" in g1.detail, g1.detail


def test_a_degraded_render_says_so_and_measures_its_shipped_glyphs():
    spec = generate_spec(8013)
    _clean_png, clean = render(spec)
    _shrunk_png, shrunk = render(spec, degrade_kind="downscale")
    assert shrunk["degraded"] == "downscale"
    assert shrunk["glyph_scale"] < 1.0
    smallest_clean = min(e["font_px"] for e in clean["elements"] if e["kind"] == "text")
    smallest_shrunk = min(e["font_px"] for e in shrunk["elements"] if e["kind"] == "text")
    assert smallest_shrunk < smallest_clean
    # the declared degraded floor is what the gate measures against, and it is
    # below the clean floor by design rather than by accident
    assert DEGRADED_GLYPH_PX < MIN_GLYPH_PX


def test_threshold_twin_crosses_the_limit_in_both_directions():
    seen = set()
    for i in range(60):
        seed = 8000 + i
        spec = generate_spec(seed)
        for task in compile_tasks(spec, seed, slots=("threshold",)):
            assert task.archetype == "threshold", (seed, task.archetype)
            _m, twin, _kind = twin_for(spec, task, seed)
            assert twin.answer != task.answer, (seed, task.answer)
            seen.add(task.answer)
    assert seen == {"above", "below"}, seen


def test_threshold_twin_still_flips_when_the_curve_sits_on_the_axis_top():
    """The old clamp snapped the raised limit onto the axis top, which reads "above"."""
    caught = 0
    for seed in range(8000, 8100):
        spec = generate_spec(seed)
        for task in compile_tasks(spec, seed, slots=("threshold",)):
            filled = spec.model_copy(deep=True)
            top = filled.line.max_value
            filled.line.series[0].values = [float(top)] * len(filled.line.series[0].values)
            if not top > filled.line.threshold:
                continue
            caught += 1
            _m, twin, _kind = twin_for(filled, task, seed)
            assert twin.answer == "below", (seed, filled.line.threshold, top)
    assert caught, "no axis-top threshold case was constructed"


def test_threshold_is_not_swallowed_by_the_ambiguity_guard():
    kinds = collections.Counter()
    for i in range(120):
        seed = 8000 + i
        for task in compile_tasks(generate_spec(seed), seed):
            if task.archetype in ("threshold", "bar_rank", "line_peak"):
                kinds[task.archetype] += 1
    assert kinds["threshold"] >= 0.25 * 120, kinds


def test_twin_budget_is_the_declared_third():
    assert 20 <= TWIN_PERCENT <= 45


def test_the_shipped_bundle_carries_the_declared_mix():
    """The built pack, not the projection: what a lab receives is the table."""
    payload = json.loads(Path("public/data/run.json").read_text())
    tasks = payload["tasks"]
    splits = collections.Counter(t["split"] for t in tasks)
    variant = sum(n for kind, n in splits.items() if kind != "in-distribution")
    assert 0.27 <= variant / len(tasks) <= 0.33, splits
    assert set(splits) >= {"in-distribution", "field-conditions", "annotation-off", "layout-shift"}
    annotated = [t for t in tasks if t["split"] == "annotation-off"]
    assert annotated, "annotation-off slice is empty"
    # the abstention unit travels with its scene's split; its questions are
    # word counts, not scale readings
    ordinal = {t["archetype"] for t in annotated if not t["archetype"].startswith("abstain")}
    assert ordinal and ordinal <= ANNOTATION_OFF_ARCHETYPES, ordinal
    archetypes = collections.Counter(t["archetype"] for t in tasks)
    # the seven single-panel archetypes hold the plan's 100-item floor; the
    # compositional ones are pruned by G7 whenever a shortcut reproduces them
    for archetype in (
        "bar_read", "gauge_zone", "threshold", "bar_rank",
        "line_peak", "light_count", "alarm_count",
    ):
        assert archetypes[archetype] >= 100, (archetype, archetypes[archetype])
    twins = sum(1 for t in tasks if t["pair_role"] == "twin")
    bases = sum(1 for t in tasks if t["pair_role"] == "base")
    # a published pair always carries both halves (DECISIONS: pair_role is published
    # only when the partner survived too), so twins/base is 1.0 by construction; the
    # budget is a share of the pack
    assert twins == bases == len(payload["pairs"]), (twins, bases, len(payload["pairs"]))
    assert 0.20 <= twins / len(tasks) <= 0.45, twins / len(tasks)
    declared = payload["run"]["mix"]["declared"]
    assert set(declared) == {kind for kind, _share in VARIANT_MIX}


def test_the_answer_cap_does_not_gut_a_binary_archetype():
    """A 50/50 split cannot reach a 45% cap; the cap must not shrink it to the floor."""
    from worker.gates.admission import answer_cap, balance_shipped
    from worker.tasks.compile import Task

    def make(i: int, answer: str) -> Task:
        spec = generate_spec(8000 + i % 5)
        task = compile_tasks(spec, 8000 + i % 5, slots=("gauge_zone",))[0]
        return task.model_copy(update={"id": f"t{i}", "archetype": "binary", "answer": answer})

    items = [make(i, "above" if i % 2 else "below") for i in range(120)]
    assert answer_cap(items) == 60
    kept, _dropped = balance_shipped(items)
    assert len(kept) == 120, len(kept)

    # a skewed set is trimmed towards the best split two answers can reach, and
    # trimmed to a pair it can actually reach — not to the two-item floor
    skewed = [make(i, "above" if i < 90 else "below") for i in range(120)]
    assert answer_cap(skewed) == 60
    kept, _dropped = balance_shipped(skewed)
    above = sum(1 for t in skewed if t.id in kept and t.answer == "above")
    below = sum(1 for t in skewed if t.id in kept and t.answer == "below")
    assert abs(above - below) <= 1, (above, below)
    assert above + below >= 60, (above, below)


def test_a_swapped_layout_moves_every_label_with_its_panel():
    """Regression: element rects are absolute boxes, so both edges move.

    ``repanel`` treated an element rect as [x, y, w, h] and shifted only x and y,
    leaving the far edge at its old position. Every text box in a swapped layout
    then read as outside its panel, G1 rejected the item, and 12 of the 27
    layout-shift scenes shipped with a single question (seed 8098 shipped 1 of
    4). The manifest says rects are [x1, y1, x2, y2] in
    ``worker/gates/admission._inside``; this pins that contract.
    """
    spec = generate_spec(8098)
    _png, manifest = render(spec, layout="swapped")
    assert manifest["layout"] == "swapped"
    checked = 0
    for el in manifest["elements"]:
        rect = el.get("rect")
        if el["kind"] != "text" or not el.get("panel") or not rect:
            continue
        x, y, w, h = manifest["panels"][el["panel"]]
        x1, y1, x2, y2 = rect
        assert x1 >= x and y1 >= y and x2 <= x + w and y2 <= y + h, (
            el["text"],
            el["panel"],
            rect,
            manifest["panels"][el["panel"]],
        )
        checked += 1
    assert checked > 20, checked


def test_a_swapped_layout_moves_every_label_with_its_panel():
    """Regression: element rects are absolute boxes, so both edges move.

    ``repanel`` treated an element rect as [x, y, w, h] and shifted only x and y,
    leaving the far edge at its old position. Every text box in a swapped layout
    then read as outside its panel, G1 rejected the item, and 12 of the 27
    layout-shift scenes shipped with a single question (seed 8098 shipped 1 of
    4). The manifest says rects are [x1, y1, x2, y2] in
    ``worker/gates/admission._inside``; this pins that contract.
    """
    spec = generate_spec(8098)
    _png, manifest = render(spec, layout="swapped")
    assert manifest["layout"] == "swapped"
    checked = 0
    for el in manifest["elements"]:
        rect = el.get("rect")
        if el["kind"] != "text" or not el.get("panel") or not rect:
            continue
        x, y, w, h = manifest["panels"][el["panel"]]
        x1, y1, x2, y2 = rect
        assert x1 >= x and y1 >= y and x2 <= x + w and y2 <= y + h, (
            el["text"],
            el["panel"],
            rect,
            manifest["panels"][el["panel"]],
        )
        checked += 1
    assert checked > 20, checked


def test_a_swapped_layout_moves_every_label_with_its_panel():
    """Regression: element rects are absolute boxes, so both edges move.

    ``repanel`` treated an element rect as [x, y, w, h] and shifted only x and y,
    leaving the far edge at its old position. Every text box in a swapped layout
    then read as outside its panel, G1 rejected the item, and 12 of the 27
    layout-shift scenes shipped with a single question (seed 8098 shipped 1 of
    4). The manifest says rects are [x1, y1, x2, y2] in
    ``worker/gates/admission._inside``; this pins that contract.
    """
    spec = generate_spec(8098)
    _png, manifest = render(spec, layout="swapped")
    assert manifest["layout"] == "swapped"
    checked = 0
    for el in manifest["elements"]:
        rect = el.get("rect")
        if el["kind"] != "text" or not el.get("panel") or not rect:
            continue
        x, y, w, h = manifest["panels"][el["panel"]]
        x1, y1, x2, y2 = rect
        assert x1 >= x and y1 >= y and x2 <= x + w and y2 <= y + h, (
            el["text"],
            el["panel"],
            rect,
            manifest["panels"][el["panel"]],
        )
        checked += 1
    assert checked > 20, checked
