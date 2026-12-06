"""Typed world specification for synthetic operations dashboards.

The spec is the constructive ground truth. Nothing in this module knows how
pixels are produced; the renderer consumes it and emits a calibration manifest
(geometry and palette only, never answers).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["CRIT", "WARN", "INFO"]
Panel = Literal["bars", "gauge", "line", "lights", "alarms"]

BAR_LABELS = ["PUMP-A", "PUMP-B", "PUMP-C", "PUMP-D", "PUMP-E", "PUMP-F"]
LIGHT_LABELS = ["PWR", "HYD", "AIR", "TMP", "NET", "AUX"]
ALARM_MESSAGES = [
    ("Bearing temp high", "CRIT"),
    ("Coolant pressure low", "WARN"),
    ("Filter differential", "INFO"),
    ("Vibration above limit", "CRIT"),
    ("Valve response slow", "WARN"),
    ("Room humidity drift", "INFO"),
]


class BarItem(BaseModel):
    label: str
    value: float


class BarPanel(BaseModel):
    title: str = "THROUGHPUT / LINES 1-6"
    unit: str = "u/min"
    items: list[BarItem]


class GaugeSpec(BaseModel):
    label: str = "HEADER PRESSURE"
    unit: str = "bar"
    value: float
    nominal_max: float
    warning_max: float


class Series(BaseModel):
    name: str
    values: list[float]


class LinePanel(BaseModel):
    title: str = "FLOW TREND / 12 H"
    axis: Literal["linear", "log"] = "linear"
    max_value: float = 100.0
    min_value: float = 5.0
    threshold: float = 70.0
    series: list[Series]


class LightSpec(BaseModel):
    label: str
    on: bool


class AlarmRow(BaseModel):
    code: str
    text: str
    severity: Severity


class Corrupt(BaseModel):
    """A deliberate pixel edit used only by the fault-injection harness."""

    kind: Literal["bar_shift", "needle", "light", "chip", "series", "blank"]
    target: int = 0
    amount: float = 0.0


class DashboardSpec(BaseModel):
    seed: int
    shift: str
    clock: str
    bars: BarPanel
    gauge: GaugeSpec
    line: LinePanel
    lights: list[LightSpec]
    alarms: list[AlarmRow]
    blank_panel: Panel | None = None
    corrupt: Corrupt | None = None
    # Abstention arms: each removes one piece of evidence the question needs,
    # leaving the panel it lives in on screen.
    gauge_bands: bool = True
    mask_alarm_chips: bool = False
    alarm_crit_badge: int | None = None


def _rng(seed: int):
    import random

    return random.Random(seed)


PEAK_CLEARANCE = 0.07  # axis fraction; ~18 px of the 260 px plot area


def axis_frac(axis: str, vmin: float, vmax: float, v: float) -> float:
    import math

    if axis == "log":
        return (math.log(v) - math.log(vmin)) / (math.log(vmax) - math.log(vmin))
    return (v - vmin) / (vmax - vmin)


def frac_value(axis: str, vmin: float, vmax: float, f: float) -> float:
    import math

    f = min(1.0, max(0.0, f))
    if axis == "log":
        return math.exp(math.log(vmin) + f * (math.log(vmax) - math.log(vmin)))
    return vmin + f * (vmax - vmin)


def peak_is_clear(axis: str, vmin: float, vmax: float, peak: float, other: list[float], j: int) -> bool:
    """True when the other series stays a readable distance from the peak at j.

    Two markers at the same height leave the topmost stroke pixel unattributable,
    so a peak next to the other series is not a fair question.
    """
    fa = axis_frac(axis, vmin, vmax, peak)
    for k in (j - 1, j, j + 1):
        if 0 <= k < len(other):
            if abs(fa - axis_frac(axis, vmin, vmax, other[k])) < PEAK_CLEARANCE:
                return False
    return True


def _separate_peaks(spans: list[list[float]], axis: str, vmin: float, vmax: float) -> None:
    for _ in range(3):
        for a, b in ((0, 1), (1, 0)):
            j = max(range(len(spans[a])), key=lambda i: spans[a][i])
            fa = axis_frac(axis, vmin, vmax, spans[a][j])
            for k in (j - 1, j, j + 1):
                if not (0 <= k < len(spans[b])):
                    continue
                fb = axis_frac(axis, vmin, vmax, spans[b][k])
                if abs(fa - fb) >= PEAK_CLEARANCE:
                    continue
                target = fa + PEAK_CLEARANCE if fa + PEAK_CLEARANCE <= 1.0 else fa - PEAK_CLEARANCE
                spans[b][k] = frac_value(axis, vmin, vmax, target)


def generate_spec(seed: int) -> DashboardSpec:
    r = _rng(seed)
    # Bar values are multiples of 5 with a >=10 gap so ranking is never a tie
    # and a "nearest 5" read is exact.
    values: list[float] = []
    while len(values) < 6:
        v = float(r.randrange(10, 96, 5))
        if all(abs(v - x) >= 10 for x in values):
            values.append(v)

    nominal_max = float(r.choice([55, 60, 65]))
    warning_max = nominal_max + float(r.choice([20, 25, 30]))
    # Steer the needle into a zone round-robin by seed so the answer prior is
    # balanced across the corpus instead of random-walk heavy on "nominal".
    zone = seed % 3
    if zone == 0:
        gauge_value = nominal_max * r.uniform(0.25, 0.75)
    elif zone == 1:
        gauge_value = nominal_max + (warning_max - nominal_max) * r.uniform(0.25, 0.75)
    else:
        gauge_value = warning_max + (100 - warning_max) * r.uniform(0.3, 0.85)
    gauge_value = min(94.0, max(6.0, gauge_value))

    axis = r.choice(["linear", "linear", "log"])
    vmax = 100.0 if axis == "linear" else 500.0
    vmin = 5.0
    n = 12
    spans = []
    for _ in range(2):
        base = r.uniform(0.25, 0.7) * vmax
        seq = []
        for i in range(n):
            drift = (i / (n - 1)) * r.uniform(-0.25, 0.55) * vmax
            jitter = r.uniform(-0.08, 0.08) * vmax
            seq.append(max(vmin, min(vmax, base + drift + jitter)))
        seq[r.randrange(4, 9)] = min(vmax, max(seq) * r.uniform(1.02, 1.12))
        spans.append(seq)
    # A peak is only readable if the other series does not run through it: two
    # markers at the same height make the topmost-pixel oracle (and a human)
    # unable to tell which value is on top. Keep the peak clear on both sides.
    _separate_peaks(spans, axis, vmin, vmax)
    # Alternate which side of the peak the limit sits on, so "above"/"below"
    # is balanced by construction.
    # For "below" seeds, keep the peak well under the axis ceiling so a limit
    # line can sit above it; otherwise every limit question answers "above".
    if seed % 2 == 1:
        cur = max(spans[0])
        if cur > vmax * 0.6:
            factor = (vmax * 0.55) / cur
            spans[0] = [max(vmin, v * factor) for v in spans[0]]
    # The rescale above moves the peak, so re-clear it: otherwise A lands back
    # on B at the same index and the peak marker is half-covered.
    _separate_peaks(spans, axis, vmin, vmax)
    top = max(spans[0])
    # Clearance is measured against the axis span, because that is what the
    # compile-time guard uses to decide a limit question is ambiguous. A fixed
    # multiple of the peak put low peaks and log axes inside that margin, so the
    # guard silently turned them into peak questions and `threshold` shipped 4
    # items out of 1,520.
    span = vmax - vmin
    if seed % 2 == 0:
        gap = r.uniform(0.09, 0.2) * span
        threshold = round(max(vmin + 10, top - gap) / 5) * 5
    else:
        gap = r.uniform(0.07, 0.18) * span
        threshold = round(min(vmax - 5, top + gap) / 5) * 5

    lights = [LightSpec(label=LIGHT_LABELS[i], on=r.random() < 0.5) for i in range(6)]
    if sum(l.on for l in lights) in (0, 6):
        lights[r.randrange(6)].on = not lights[r.randrange(6)].on

    alarm_pool = list(ALARM_MESSAGES)
    r.shuffle(alarm_pool)
    alarms = [
        AlarmRow(
            code=f"ALM-{r.randrange(1000, 9800)}",
            text=text,
            severity=sev,
        )
        for text, sev in alarm_pool[:5]
    ]

    return DashboardSpec(
        seed=seed,
        shift=f"SHIFT {r.choice(['01', '02', '03'])}",
        clock=f"{r.randrange(0, 24):02d}:{r.randrange(0, 60):02d}",
        bars=BarPanel(items=[BarItem(label=BAR_LABELS[i], value=values[i]) for i in range(6)]),
        gauge=GaugeSpec(value=gauge_value, nominal_max=nominal_max, warning_max=warning_max),
        line=LinePanel(
            axis=axis,
            max_value=vmax,
            min_value=vmin,
            threshold=threshold,
            series=[Series(name="FLOW-A", values=spans[0]), Series(name="FLOW-B", values=spans[1])],
        ),
        lights=lights,
        alarms=alarms,
    )


def twin_spec(spec: DashboardSpec, seed: int) -> tuple[DashboardSpec, str]:
    """Minimal-edit twin whose answer to the paired question must flip."""
    r = _rng(seed)
    twin = spec.model_copy(deep=True)
    kind = r.choice(["bar_shift", "needle", "light", "chip"])
    if kind == "bar_shift":
        target = r.randrange(6)
        twin.bars.items[target].value = float(
            min(95, max(10, twin.bars.items[target].value + r.choice([-25, 25])))
        )
        # Guarantee a flip of the "highest" answer by making the target dominant.
        others = [i for i in range(6) if i != target]
        peak = max(twin.bars.items[i].value for i in others)
        if twin.bars.items[target].value <= peak:
            twin.bars.items[target].value = min(95.0, peak + 15)
        else:
            twin.bars.items[target].value = max(10.0, min(twin.bars.items[i].value for i in others) - 5)
    elif kind == "needle":
        zones = [twin.gauge.nominal_max, twin.gauge.warning_max]
        cur = twin.gauge.value
        if cur < zones[0]:
            twin.gauge.value = (zones[0] + zones[1]) / 2
        elif cur < zones[1]:
            twin.gauge.value = min(95.0, zones[1] + 8)
        else:
            twin.gauge.value = zones[0] / 2
    elif kind == "light":
        target = r.randrange(6)
        twin.lights[target].on = not twin.lights[target].on
    else:
        target = r.randrange(5)
        cur = twin.alarms[target].severity
        twin.alarms[target].severity = "WARN" if cur == "CRIT" else "CRIT"
    twin.seed = seed
    return twin, kind
