"""Fault-injection harness for the pixel oracle.

Renders deliberately corrupted variants whose answer is known to change, then
checks that the oracle detects the change. If it does not, the oracle — not the
model — is the thing that is broken, and the run is quarantined.
"""
from __future__ import annotations

from typing import Any

from worker.render.scene import render
from worker.tasks.compile import Task, zone_for
from worker.verify.oracles import OracleError, oracle_answer
from worker.world.spec import (
    PEAK_CLEARANCE,
    DashboardSpec,
    axis_frac,
    frac_value,
    generate_spec,
)


def _task(arch: str, spec: DashboardSpec, ref: dict, answer: str, answer_type: str, tol: float | None = None) -> Task:
    return Task(
        id="fault",
        archetype=arch,  # type: ignore[arg-type]
        capability="",
        difficulty="medium",
        question="",
        answer=answer,
        answer_type=answer_type,  # type: ignore[arg-type]
        tolerance=tol,
        ref=ref,
        spec_seed=spec.seed,
        image_key="fault",
    )


def _bar_truth(spec: DashboardSpec, idx: int) -> str:
    return str(int(round(spec.bars.items[idx].value / 5) * 5))


def _lit(spec: DashboardSpec) -> str:
    return str(sum(1 for l in spec.lights if l.on))


def _chips(spec: DashboardSpec, sev: str) -> str:
    return str(sum(1 for a in spec.alarms if a.severity == sev))


def _peak_truth(spec: DashboardSpec) -> str:
    return str(int(round(max(spec.line.series[0].values) / 5) * 5))


def _matches(task: Task, answer: str | None) -> bool:
    if answer is None:
        return False
    if task.answer_type == "number":
        return abs(float(answer) - float(task.answer)) <= (task.tolerance or 0)
    return answer == task.answer


def mutations(spec: DashboardSpec) -> list[tuple[str, DashboardSpec, Task, Task]]:
    """Return (kind, mutated spec, mutated-truth task, base-truth task)."""
    out: list[tuple[str, DashboardSpec, Task, Task]] = []

    # 1. bar height shift
    m = spec.model_copy(deep=True)
    v = m.bars.items[0].value
    m.bars.items[0].value = v + 25 if v <= 70 else v - 25
    out.append(
        (
            "bar_shift",
            m,
            _task("bar_read", m, {"bar": m.bars.items[0].label}, _bar_truth(m, 0), "number", 3.0),
            _task("bar_read", spec, {"bar": spec.bars.items[0].label}, _bar_truth(spec, 0), "number", 3.0),
        )
    )

    # 2. needle moved into a different zone
    m = spec.model_copy(deep=True)
    cur = zone_for(m)
    if cur == "nominal":
        m.gauge.value = (m.gauge.nominal_max + m.gauge.warning_max) / 2
    elif cur == "warning":
        m.gauge.value = min(95.0, m.gauge.warning_max + 8)
    else:
        m.gauge.value = m.gauge.nominal_max / 2
    out.append(
        (
            "needle",
            m,
            _task("gauge_zone", m, {}, zone_for(m), "label"),
            _task("gauge_zone", spec, {}, zone_for(spec), "label"),
        )
    )

    # 3. one lamp toggled
    m = spec.model_copy(deep=True)
    m.lights[0].on = not m.lights[0].on
    out.append(
        (
            "light",
            m,
            _task("light_count", m, {}, _lit(m), "number", 0.0),
            _task("light_count", spec, {}, _lit(spec), "number", 0.0),
        )
    )

    # 4. severity chip swapped
    m = spec.model_copy(deep=True)
    idx = next((i for i, a in enumerate(m.alarms) if a.severity == "CRIT"), 0)
    m.alarms[idx].severity = "WARN" if m.alarms[idx].severity == "CRIT" else "CRIT"
    out.append(
        (
            "chip",
            m,
            _task("alarm_count", m, {"severity": "CRIT"}, _chips(m, "CRIT"), "number", 0.0),
            _task("alarm_count", spec, {"severity": "CRIT"}, _chips(spec, "CRIT"), "number", 0.0),
        )
    )

    # 5. series rescaled — no clipping (a clipped plateau hides the interior
    # marker) and the moved peak must stay clear of the other series, or the
    # apex is genuinely unreadable and the mutation proves nothing.
    m = spec.model_copy(deep=True)
    L = spec.line
    base_vals = list(L.series[0].values)
    top = max(base_vals)
    others = [list(s.values) for s in L.series[1:]]
    top_frac = axis_frac(L.axis, L.min_value, L.max_value, top)
    best: list[float] | None = None
    best_gap = -1.0
    for target in (0.55, 0.35, 0.8, 0.25, 0.65, 0.45, 0.15, 0.9, 0.1):
        tv = frac_value(L.axis, L.min_value, L.max_value, target)
        vals = [max(L.min_value, v * tv / top) for v in base_vals]
        peak = max(vals)
        j = vals.index(peak)
        peak_frac = axis_frac(L.axis, L.min_value, L.max_value, peak)
        if abs(peak_frac - top_frac) < 0.15:
            continue
        gap = min(
            (
                min(
                    abs(peak_frac - axis_frac(L.axis, L.min_value, L.max_value, o[k]))
                    for k in (j - 1, j, j + 1)
                    if 0 <= k < len(o)
                )
                for o in others
            ),
            default=1.0,
        )
        if gap >= PEAK_CLEARANCE:
            best, best_gap = vals, gap
            break
        if gap > best_gap:
            best, best_gap = vals, gap
    if best is not None and best_gap >= PEAK_CLEARANCE:
        m.line.series[0].values = best
    out.append(
        (
            "series",
            m,
            _task("line_peak", m, {"series": "FLOW-A"}, _peak_truth(m), "number", 8.0),
            _task("line_peak", spec, {"series": "FLOW-A"}, _peak_truth(spec), "number", 8.0),
        )
    )

    # 6. panel blanked -> must abstain
    m = spec.model_copy(deep=True)
    m.blank_panel = "alarms"
    out.append(
        (
            "blank",
            m,
            _task("abstain", m, {"severity": "CRIT"}, "undetermined", "abstain"),
            _task("alarm_count", spec, {"severity": "CRIT"}, _chips(spec, "CRIT"), "number", 0.0),
        )
    )
    return out


def run_fault_injection(seeds: list[int]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    clean_ok = clean_total = 0
    detected = mutations_total = 0

    for seed in seeds:
        spec = generate_spec(seed)
        png, manifest = render(spec)
        for kind, mutated, truth, base in mutations(spec):
            mpng, mmanifest = render(mutated)
            if kind == "blank":
                truth_answer = "undetermined"
            else:
                truth_answer = truth.answer
            # clean control: the untouched image must agree with base truth
            try:
                o_clean = oracle_answer(png, manifest, base)
                clean_total += 1
                if _matches(base, o_clean):
                    clean_ok += 1
            except OracleError:
                clean_total += 1
            # mutated image must yield the mutated truth and differ from the base
            try:
                o_mut = oracle_answer(mpng, mmanifest, truth)
                mutations_total += 1
                flipped = not _matches(base, truth_answer) if truth.answer_type == "number" else truth_answer != base.answer
                hit = flipped and _matches(truth, o_mut)
                if hit:
                    detected += 1
                rows.append(
                    {
                        "seed": seed,
                        "kind": kind,
                        "expected": truth_answer,
                        "oracle": o_mut,
                        "base": base.answer,
                        "detected": hit,
                    }
                )
            except OracleError as exc:
                mutations_total += 1
                rows.append(
                    {
                        "seed": seed,
                        "kind": kind,
                        "expected": truth_answer,
                        "oracle": None,
                        "base": base.answer,
                        "detected": False,
                        "error": str(exc),
                    }
                )

    misses = [r for r in rows if not r["detected"]]
    return {
        "mutations": mutations_total,
        "detected": detected,
        "detection_rate": round(detected / mutations_total, 4) if mutations_total else 0.0,
        "clean_checks": clean_total,
        "clean_agreement": round(clean_ok / clean_total, 4) if clean_total else 0.0,
        "misses": misses[:10],
        "by_kind": _by_kind(rows),
    }


def _by_kind(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kinds: dict[str, dict[str, int]] = {}
    for r in rows:
        k = kinds.setdefault(r["kind"], {"n": 0, "hit": 0})
        k["n"] += 1
        k["hit"] += int(r["detected"])
    return [
        {"kind": k, "n": v["n"], "detected": v["hit"], "rate": round(v["hit"] / v["n"], 4)}
        for k, v in sorted(kinds.items())
    ]
