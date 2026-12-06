"""Compile a world spec into typed visual tasks.

Every task carries a constructive answer derived from the spec, plus a
tolerance/tie rule. Compositional items also carry a program: a typed
expression tree over readers that the pixel oracle evaluates hop by hop.
"""
from __future__ import annotations

import math
import random
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel

from worker.mix import ANNOTATION_OFF_ARCHETYPES, COMPOSITIONAL, SCENE_SLOTS, plan_scene
from worker.tasks import ir
from worker.world.spec import DashboardSpec

Archetype = Literal[
    "bar_read",
    "bar_rank",
    "gauge_zone",
    "light_count",
    "alarm_count",
    "line_peak",
    "threshold",
    "abstain",
    "bar_above_peak",
    "gauge_gated_rank",
    "alarm_gated_lights",
    "series_higher_peak",
    "abstain_restored",
]

CAPABILITY = {
    "bar_read": "direct read",
    "bar_rank": "comparison",
    "gauge_zone": "zone classification",
    "light_count": "counting",
    "alarm_count": "counting",
    "line_peak": "chart extraction",
    "threshold": "threshold judgement",
    "abstain": "abstention",
    "bar_above_peak": "compositional",
    "gauge_gated_rank": "compositional",
    "alarm_gated_lights": "compositional",
    "series_higher_peak": "compositional",
    "abstain_restored": "abstention control",
}


class Task(BaseModel):
    id: str
    archetype: Archetype
    capability: str
    difficulty: str | None = None
    question: str
    answer: str
    answer_type: Literal["number", "label", "abstain"]
    tolerance: float | None = None
    ref: dict = {}
    spec_seed: int
    image_key: str
    pair_id: str | None = None
    pair_role: Literal["base", "twin"] | None = None
    program: dict[str, Any] | None = None
    hops: list[dict[str, Any]] | None = None
    depth: int = 1
    split: str = "in-distribution"
    variant: str = "clean"
    frame: dict[str, Any] = {}


def _pick(r: random.Random, options: list[str]) -> str:
    return r.choice(options)


def zone_for(spec: DashboardSpec) -> str:
    g = spec.gauge
    if g.value < g.nominal_max:
        return "nominal"
    if g.value < g.warning_max:
        return "warning"
    return "critical"


def gauge_question(spec: DashboardSpec, rng: random.Random) -> str:
    return _pick(
        rng,
        [
            "Which zone is the header pressure gauge in: nominal, warning or critical?",
            "Classify the header pressure gauge: nominal, warning or critical.",
            "Is the header pressure gauge nominal, warning or critical?",
        ],
    )


def line_tolerance(spec: DashboardSpec, peak: float) -> float:
    """The finest tolerance the rendered axis can honestly support.

    A log axis compresses value into ~260px, so one pixel near the peak is worth
    peak*ln(vmax/vmin)/260. Grading finer than ~1.5px would measure anti-aliasing
    rather than reading skill.
    """
    px = 260.0
    if spec.line.axis == "log":
        per_px = peak * math.log(spec.line.max_value / spec.line.min_value) / px
    else:
        per_px = (spec.line.max_value - spec.line.min_value) / px
    return round(max(4.0, 1.5 * per_px), 1)


def _composed_task(spec: DashboardSpec, seed: int, program: dict[str, Any], *, idx: int, question: str,
                   archetype: Archetype, answer_type: Literal["number", "label"]) -> Task:
    return Task(
        id=f"{seed}-compose{idx}",
        archetype=archetype,
        capability="compositional",
        question=question,
        answer=ir.spec_answer(program, spec),
        answer_type=answer_type,
        spec_seed=seed,
        image_key=f"{seed}",
        program=program,
        hops=ir.hop_list(program, spec),
        depth=ir.depth(program),
    )


def _compose(
    spec: DashboardSpec,
    seed: int,
    r: random.Random,
    wanted: Sequence[str] | None = None,
    allowed: frozenset[str] | None = None,
) -> list[Task]:
    """The compositional items the scene was planned to ask, if G7-effective.

    Every template is built, then pruned: the item survives only when no
    shortcut program reproduces its answer. A spec where the gauge happens to
    be nominal would make the "is it critical" clause decorative, so that
    candidate is dropped at generation time — the admission gate then rarely
    has anything to reject, which is how a gate that can fail should look.
    A planned template that pruning removes is replaced by another
    compositional item, so a scene asks the number the mix planned.
    """
    bar_labels = [b.label for b in spec.bars.items]
    peak_a = max(spec.line.series[0].values)
    peak_b = max(spec.line.series[1].values)
    cands: list[tuple[str, dict[str, Any], str, str, float | None]] = []

    cands.append(
        (
            "bar_above_peak",
            {"op": "count_bars_above", "value": {"op": "line_peak", "series": "FLOW-A"},
             "_prune": [{"op": "count_bars_above", "value": {"op": "const", "value": 50}}]},
            _pick(
                r,
                [
                    "How many of the six pumps read above the peak of the FLOW-A trend?",
                    "Count the pump bars whose value exceeds the FLOW-A peak.",
                ],
            ),
            "number",
            None,
        )
    )
    cands.append(
        (
            "series_higher_peak",
            {
                "op": "if",
                "cond": {"op": "compare", "test": ">", "lhs": {"op": "line_peak", "series": "FLOW-A"},
                         "rhs": {"op": "line_peak", "series": "FLOW-B"}},
                "then": {"op": "line_peak", "series": "FLOW-A"},
                "else": {"op": "line_peak", "series": "FLOW-B"},
                "_prune": [{"op": "line_peak", "series": "FLOW-A"}],
            },
            _pick(
                r,
                [
                    "Which of FLOW-A and FLOW-B reaches the higher peak? Give that peak to the nearest 5.",
                    "Take the series with the taller peak and read it, nearest 5.",
                ],
            ),
            "number",
            line_tolerance(spec, max(peak_a, peak_b)),
        )
    )
    cands.append(
        (
            "gauge_gated_rank",
            {
                "op": "if",
                "cond": {"op": "eq", "lhs": {"op": "gauge_zone"}, "rhs": {"op": "const", "value": "critical"}},
                "then": {"op": "rank_bar", "order": "max"},
                "else": {"op": "rank_bar", "order": "min"},
            },
            _pick(
                r,
                [
                    "If the header pressure gauge is in the critical zone, name the pump with the highest throughput; otherwise name the pump with the lowest.",
                    "Gauge critical? Then give the top pump by throughput. If not, give the bottom pump.",
                ],
            ),
            "label",
            None,
        )
    )
    cands.append(
        (
            "alarm_gated_lights",
            {
                "op": "if",
                "cond": {"op": "compare", "test": ">", "lhs": {"op": "count_alarms", "severity": "CRIT"},
                         "rhs": {"op": "count_alarms", "severity": "WARN"}},
                "then": {"op": "count_lights"},
                "else": {"op": "lights_off"},
            },
            _pick(
                r,
                [
                    "If there are more CRIT alarms than WARN alarms, how many indicator lamps are lit? Otherwise, how many are dark?",
                    "More CRIT than WARN alarms? Count the lit lamps if so, otherwise count the dark lamps.",
                ],
            ),
            "number",
            None,
        )
    )

    r.shuffle(cands)
    planned = [c for c in cands if wanted is None or c[0] in wanted]
    planned_ids = {c[0] for c in planned}
    fill = [c for c in cands if c[0] not in planned_ids and (allowed is None or c[0] in allowed)]
    limit = len(planned) if wanted is not None else 2
    out: list[Task] = []
    for archetype, program, question, answer_type, tol in planned + fill:
        if len(out) >= limit:
            break
        answer = ir.spec_answer(program, spec)
        pruned = [ir.spec_answer(p, spec) for p in ir.prune(program, spec)]
        if answer in pruned:
            continue
        task = _composed_task(
            spec, seed, program, idx=len(out) + 1, question=question,
            archetype=archetype, answer_type=answer_type,
        )
        task.tolerance = tol
        out.append(task)
    return out


def frame_of(spec: DashboardSpec) -> dict[str, Any]:
    return {
        "bars_vmin": 0.0,
        "bars_vmax": 100.0,
        "line_vmin": float(spec.line.min_value),
        "line_vmax": float(spec.line.max_value),
        "line_scale": spec.line.axis,
    }


def compile_tasks(
    spec: DashboardSpec,
    seed: int,
    *,
    slots: Sequence[str] | None = None,
    twin: bool = False,
    pair_id: str | None = None,
) -> list[Task]:
    """The items one scene asks: the slot plan, drawn from the declared mix."""
    asks = frozenset(slots if slots is not None else plan_scene(seed))
    r = random.Random(seed * 7919 + 13)
    tasks: list[Task] = []
    image_key = f"{seed}"
    role: Literal["base", "twin"] | None = "twin" if twin else "base"

    def add(**kw) -> None:
        tasks.append(
            Task(
                spec_seed=seed,
                image_key=image_key,
                pair_id=pair_id,
                pair_role=role if pair_id else None,
                **kw,
            )
        )

    bars = spec.bars.items
    if "bar_read" in asks:
        target = bars[r.randrange(6)]
        add(
            id=f"{seed}-bar",
            archetype="bar_read",
            capability=CAPABILITY["bar_read"],
            question=_pick(
                r,
                [
                    f"What value does {target.label} read on the throughput chart? Answer to the nearest 5.",
                    f"Read the throughput bar for {target.label}. Give the value to the nearest 5.",
                    f"On the bar chart, what throughput does {target.label} show? Nearest 5.",
                ],
            ),
            answer=str(int(round(target.value / 5) * 5)),
            answer_type="number",
            tolerance=3.0,
            ref={"bar": target.label},
        )

    if "gauge_zone" in asks:
        add(
            id=f"{seed}-gauge",
            archetype="gauge_zone",
            capability=CAPABILITY["gauge_zone"],
            question=gauge_question(spec, r),
            answer=zone_for(spec),
            answer_type="label",
            ref={},
        )

    # The two counting questions look at different panels, so a scene that
    # planned both asks both. They used to be mutually exclusive, which starved
    # light_count to 58 items against its declared share.
    if "light_count" in asks:
        lit = sum(1 for l in spec.lights if l.on)
        add(
            id=f"{seed}-lights",
            archetype="light_count",
            capability=CAPABILITY["light_count"],
            question=_pick(
                r,
                [
                    "How many of the six indicator lights are lit?",
                    "Count the lit indicator lamps. How many are on?",
                ],
            ),
            answer=str(lit),
            answer_type="number",
            tolerance=0.0,
            ref={},
        )
    if "alarm_count" in asks:
        sev = "CRIT" if r.random() < 0.6 else "WARN"
        cnt = sum(1 for a in spec.alarms if a.severity == sev)
        add(
            id=f"{seed}-alarms",
            archetype="alarm_count",
            capability=CAPABILITY["alarm_count"],
            question=_pick(
                r,
                [
                    f"How many {sev} alarms are listed in the alarm table?",
                    f"Count the {sev} rows in the alarm table.",
                ],
            ),
            answer=str(cnt),
            answer_type="number",
            tolerance=0.0,
            ref={"severity": sev},
        )

    # chart task, from the plan; a threshold within 5% of the peak draws an
    # ambiguous crossing, so that item is not asked rather than made unfair
    peak_a = max(spec.line.series[0].values)
    top = peak_a
    span = spec.line.max_value - spec.line.min_value

    if "bar_rank" in asks:
        best = max(bars, key=lambda b: b.value)
        add(
            id=f"{seed}-rank",
            archetype="bar_rank",
            capability=CAPABILITY["bar_rank"],
            question=_pick(
                r,
                [
                    "Which pump shows the highest throughput?",
                    "Rank by throughput: which pump is highest?",
                ],
            ),
            answer=best.label,
            answer_type="label",
            ref={},
        )
    if "line_peak" in asks:
        add(
            id=f"{seed}-peak",
            archetype="line_peak",
            capability=CAPABILITY["line_peak"],
            question=_pick(
                r,
                [
                    "What is the peak value of the FLOW-A series, to the nearest 5?",
                    "Read the highest point of the FLOW-A trend. Nearest 5.",
                ],
            ),
            answer=str(int(round(top / 5) * 5)),
            answer_type="number",
            tolerance=line_tolerance(spec, top),
            ref={"series": "FLOW-A"},
        )
    if "threshold" in asks and abs(top - spec.line.threshold) >= 0.05 * span:
        add(
            id=f"{seed}-thresh",
            archetype="threshold",
            capability=CAPABILITY["threshold"],
            question=_pick(
                r,
                [
                    "Does the FLOW-A series rise above the threshold line? Answer above or below.",
                    "Is the FLOW-A peak above the red threshold line? Answer above or below.",
                ],
            ),
            answer="above" if peak_a > spec.line.threshold else "below",
            answer_type="label",
            ref={"series": "FLOW-A"},
        )

    ordinal_only = bool(asks) and asks <= ANNOTATION_OFF_ARCHETYPES
    tasks.extend(
        _compose(
            spec,
            seed,
            r,
            wanted=[a for a, _share in SCENE_SLOTS if a in COMPOSITIONAL and a in asks],
            allowed=ANNOTATION_OFF_ARCHETYPES if ordinal_only else None,
        )
    )
    fr = frame_of(spec)
    for t in tasks:
        t.frame = fr
    return tasks


ABSTAIN_CONDITIONS = ("blank", "occluded", "field_absent", "contradiction")

_ABSTAIN_QUESTIONS = {
    "blank": "Are there more CRIT alarms than WARN alarms listed in the alarm table?",
    "occluded": "Are there more CRIT alarms than WARN alarms listed in the alarm table?",
    "field_absent": "Which pressure zone is the header pressure needle in: nominal, warning or critical?",
    "contradiction": (
        "The CRIT-ACTIVE badge and the alarm table should report the same number of CRIT alarms. "
        "How many CRIT alarms are active right now?"
    ),
}


def abstain_unit(
    spec: DashboardSpec, seed: int, condition: str
) -> tuple[DashboardSpec, Task, DashboardSpec, Task]:
    """One abstention item and the restored twin that proves it was answerable.

    Each condition withdraws a single piece of evidence while leaving its panel
    on screen, so the question has no honest numeric default: a blanked table, a
    masked severity chip, an unbanded dial, and a count badge that disagrees
    with the rows it summarises.
    """
    if condition not in ABSTAIN_CONDITIONS:
        raise ValueError(f"unknown abstention condition {condition}")
    r = random.Random(seed * 31 + 7)
    question = _ABSTAIN_QUESTIONS[condition]
    crit = sum(1 for a in spec.alarms if a.severity == "CRIT")
    warn = sum(1 for a in spec.alarms if a.severity == "WARN")

    base = spec.model_copy()
    if condition == "blank":
        base.blank_panel = "alarms"
        twin = spec.model_copy()
        answer, answer_type, restored = ("yes" if crit > warn else "no"), "label", "crit_vs_warn"
    elif condition == "occluded":
        base.mask_alarm_chips = True
        twin = spec.model_copy()
        answer, answer_type, restored = ("yes" if crit > warn else "no"), "label", "crit_vs_warn"
    elif condition == "field_absent":
        base.gauge_bands = False
        twin = spec.model_copy()
        answer, answer_type, restored = zone_for(spec), "label", "zone"
    else:
        delta = r.choice([d for d in (1, 2, -1, -2) if 0 <= crit + d <= 9])
        base.alarm_crit_badge = crit + delta
        twin = spec.model_copy(update={"alarm_crit_badge": crit})
        answer, answer_type, restored = str(crit), "number", "crit_count"

    base_task = Task(
        id=f"{seed}-absent",
        archetype="abstain",
        capability=CAPABILITY["abstain"],
        question=question,
        answer="undetermined",
        answer_type="abstain",
        ref={"condition": condition, "severity": "CRIT"},
        spec_seed=seed,
        image_key=f"{seed}-absent",
    )
    twin_task = Task(
        id=f"{seed}-absent-t",
        archetype="abstain_restored",
        capability=CAPABILITY["abstain_restored"],
        question=question,
        answer=answer,
        answer_type=answer_type,
        ref={"condition": condition, "restored": restored, "severity": "CRIT"},
        spec_seed=seed,
        image_key=f"{seed}-absent-t",
    )
    return base, base_task, twin, twin_task


def abstain_task(spec: DashboardSpec, seed: int) -> Task:
    """A companion item whose evidence is deliberately absent."""
    return abstain_unit(spec, seed, "blank")[1]
