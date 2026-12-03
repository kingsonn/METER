"""Compile a world spec into typed visual tasks.

Every task carries a constructive answer derived from the spec, plus a
tolerance/tie rule. The oracle later re-derives the same answer from pixels.
"""
from __future__ import annotations

import math
import random
from typing import Literal

from pydantic import BaseModel

from worker.world.spec import DashboardSpec, Panel

Archetype = Literal[
    "bar_read",
    "bar_rank",
    "gauge_zone",
    "light_count",
    "alarm_count",
    "line_peak",
    "threshold",
    "abstain",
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
}


class Task(BaseModel):
    id: str
    archetype: Archetype
    capability: str
    difficulty: Literal["easy", "medium", "hard"]
    question: str
    answer: str
    answer_type: Literal["number", "label", "abstain"]
    tolerance: float | None = None
    ref: dict = {}
    spec_seed: int
    image_key: str
    pair_id: str | None = None
    pair_role: Literal["base", "twin"] | None = None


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


def compile_tasks(spec: DashboardSpec, seed: int, *, twin: bool = False, pair_id: str | None = None) -> list[Task]:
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
    bi = r.randrange(6)
    target = bars[bi]
    add(
        id=f"{seed}-bar",
        archetype="bar_read",
        capability=CAPABILITY["bar_read"],
        difficulty="easy",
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

    add(
        id=f"{seed}-gauge",
        archetype="gauge_zone",
        capability=CAPABILITY["gauge_zone"],
        difficulty="easy",
        question=gauge_question(spec, r),
        answer=zone_for(spec),
        answer_type="label",
        ref={},
    )

    if r.random() < 0.6:
        lit = sum(1 for l in spec.lights if l.on)
        add(
            id=f"{seed}-lights",
            archetype="light_count",
            capability=CAPABILITY["light_count"],
            difficulty="easy",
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
    else:
        sev = "CRIT" if r.random() < 0.6 else "WARN"
        cnt = sum(1 for a in spec.alarms if a.severity == sev)
        add(
            id=f"{seed}-alarms",
            archetype="alarm_count",
            capability=CAPABILITY["alarm_count"],
            difficulty="medium",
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

    # chart task, rotated; guard against ambiguous threshold/peak cases
    peak_a = max(spec.line.series[0].values)
    peak_b = max(spec.line.series[1].values)
    top = peak_a
    second = peak_b
    span = spec.line.max_value - spec.line.min_value
    chart_choice = r.choice(["rank", "peak", "threshold"])
    if chart_choice == "threshold" and abs(top - spec.line.threshold) < 0.05 * span:
        chart_choice = "peak"

    if chart_choice == "rank":
        best = max(bars, key=lambda b: b.value)
        add(
            id=f"{seed}-rank",
            archetype="bar_rank",
            capability=CAPABILITY["bar_rank"],
            difficulty="medium",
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
    elif chart_choice == "peak":
        peak = peak_a
        add(
            id=f"{seed}-peak",
            archetype="line_peak",
            capability=CAPABILITY["line_peak"],
            difficulty="hard" if spec.line.axis == "log" else "medium",
            question=_pick(
                r,
                [
                    "What is the peak value of the FLOW-A series, to the nearest 5?",
                    "Read the highest point of the FLOW-A trend. Nearest 5.",
                ],
            ),
            answer=str(int(round(peak / 5) * 5)),
            answer_type="number",
            tolerance=line_tolerance(spec, peak),
            ref={"series": "FLOW-A"},
        )
    else:
        add(
            id=f"{seed}-thresh",
            archetype="threshold",
            capability=CAPABILITY["threshold"],
            difficulty="hard",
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
    return tasks


def abstain_task(spec: DashboardSpec, seed: int) -> Task:
    """A companion item whose evidence is deliberately absent."""
    r = random.Random(seed * 31 + 5)
    sev = "CRIT"
    return Task(
        id=f"{seed}-absent",
        archetype="abstain",
        capability=CAPABILITY["abstain"],
        difficulty="medium",
        question=(
            f"How many {sev} alarms are listed in the alarm table?"
            if r.random() < 0.5
            else f"Count the {sev} rows in the alarm table."
        ),
        answer="undetermined",
        answer_type="abstain",
        ref={"severity": sev},
        spec_seed=seed,
        image_key=f"{seed}-absent",
    )
