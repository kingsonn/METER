"""Program IR for compositional questions.

A program is a small typed expression tree over dashboard readers. It is
evaluated three ways:

* against the world spec (the constructive answer),
* against pixel readers (the oracle answer), and
* after pruning one sub-expression (the effective-question gate, G7).

Keeping the three evaluators over the same tree is what lets a two-hop item be
scored per hop and joint, instead of as one opaque string.
"""
from __future__ import annotations

import copy
from typing import Any, Callable

from worker.world.spec import DashboardSpec

# Result kind of each op, used for formatting and for the twin flip check.
KIND: dict[str, str] = {
    "read_bar": "number",
    "line_peak": "number",
    "count_lights": "number",
    "lights_off": "number",
    "count_alarms": "number",
    "count_bars_above": "number",
    "rank_bar": "label",
    "gauge_zone": "label",
    "threshold_check": "label",
    "const": "const",
    "compare": "bool",
    "eq": "bool",
    "if": "branch",
}

TWO_HOP = ("bar_above_peak", "gauge_gated_rank", "alarm_gated_lights", "series_higher_peak")


def round5(v: float) -> int:
    return int(round(v / 5) * 5)


def spec_value(node: dict[str, Any], spec: DashboardSpec) -> Any:
    op = node["op"]
    if op == "const":
        return node["value"]
    if op == "read_bar":
        item = next(b for b in spec.bars.items if b.label == node["bar"])
        return round5(item.value)
    if op == "line_peak":
        idx = 0 if node["series"] == "FLOW-A" else 1
        return round5(max(spec.line.series[idx].values))
    if op == "count_lights":
        return sum(1 for l in spec.lights if l.on)
    if op == "lights_off":
        return 6 - sum(1 for l in spec.lights if l.on)
    if op == "count_alarms":
        return sum(1 for a in spec.alarms if a.severity == node["severity"])
    if op == "count_bars_above":
        cut = spec_value(node["value"], spec)
        return sum(1 for b in spec.bars.items if round5(b.value) > cut)
    if op == "rank_bar":
        key = max if node.get("order", "max") == "max" else min
        return key(spec.bars.items, key=lambda b: b.value).label
    if op == "gauge_zone":
        g = spec.gauge
        return "nominal" if g.value < g.nominal_max else ("warning" if g.value < g.warning_max else "critical")
    if op == "threshold_check":
        idx = 0 if node["series"] == "FLOW-A" else 1
        return "above" if max(spec.line.series[idx].values) > spec.line.threshold else "below"
    if op in ("compare", "eq"):
        a = spec_value(node["lhs"], spec)
        b = spec_value(node["rhs"], spec)
        if op == "eq":
            return a == b
        return a > b if node["test"] == ">" else a < b
    if op == "if":
        return spec_value(node["then"] if spec_value(node["cond"], spec) else node["else"], spec)
    raise ValueError(f"unknown op {op}")


def spec_answer(node: dict[str, Any], spec: DashboardSpec) -> str:
    v = spec_value(node, spec)
    if isinstance(v, bool):
        raise ValueError("program result must not be boolean")
    return str(int(v)) if isinstance(v, (int, float)) else str(v)


HOP_TEXT: dict[str, str] = {
    "peak": "Read the peak of {series} (nearest 5).",
    "zone": "Classify the header pressure gauge.",
    "crit": "Count the CRIT alarms.",
    "warn": "Count the WARN alarms.",
    "lit": "Count the lit indicator lamps.",
    "max": "Find the pump with the highest throughput.",
    "min": "Find the pump with the lowest throughput.",
    "above": "Count the pumps above that peak.",
}


def hop_list(node: dict[str, Any], spec: DashboardSpec) -> list[dict[str, Any]]:
    """The sub-answers a solver must obtain, in reading order."""
    hops: list[dict[str, Any]] = []
    op = node["op"]

    def push(key: str, label: str, sub: dict[str, Any]) -> None:
        hops.append({"hop": len(hops) + 1, "kind": key, "question": label, "answer": spec_answer(sub, spec)})

    if op == "count_bars_above":
        push("peak", HOP_TEXT["peak"].format(series="FLOW-A"), node["value"])
        push("above", HOP_TEXT["above"], node)
    elif op == "if":
        cond = node["cond"]
        if cond["op"] == "eq" and cond["lhs"]["op"] == "gauge_zone":
            push("zone", HOP_TEXT["zone"], cond["lhs"])
        elif cond["op"] == "compare":
            for side in (cond["lhs"], cond["rhs"]):
                if side["op"] == "count_alarms":
                    push(side["severity"].lower(), HOP_TEXT[side["severity"].lower()], side)
                elif side["op"] == "line_peak":
                    series = side["series"]
                    push("peak", HOP_TEXT["peak"].format(series=series), side)
        branch = node["then"]
        if branch["op"] in ("rank_bar", "line_peak", "count_lights", "lights_off"):
            key = {"rank_bar": branch.get("order", "max"), "line_peak": "peak", "count_lights": "lit", "lights_off": "lit"}[
                branch["op"]
            ]
            push(key, HOP_TEXT[key], branch)
    return hops


def prune(node: dict[str, Any], spec: "DashboardSpec | None" = None) -> list[dict[str, Any]]:
    """Strictly shorter programs that could answer the same item.

    G7 rejects an item when a pruned program yields the same answer: the text
    then contains a clause a shortcut solver can ignore.

    For ``if`` the meaningful shortcut is *forcing the branch that was not
    taken* — if that branch gives the same answer, the condition is decorative.
    Constructors may also name their own shortcut programs (``_prune``), which
    is how a fixed-constant read is tested against a computed one.
    """
    extras = list(node.get("_prune") or [])
    op = node["op"]
    if op == "if":
        if spec is None:
            return extras
        taken_then = bool(spec_value(node["cond"], spec))
        return extras + [node["else"] if taken_then else node["then"]]
    if op == "count_bars_above" and not extras:
        return [{"op": "count_bars_above", "value": {"op": "const", "value": 50}}]
    return extras


def render_program(node: dict[str, Any]) -> str:
    op = node["op"]
    if op == "const":
        return repr(node["value"])
    if op == "read_bar":
        return f"bar({node['bar']})"
    if op == "line_peak":
        return f"peak({node['series']})"
    if op == "count_lights":
        return "count(lit lamps)"
    if op == "lights_off":
        return "count(dark lamps)"
    if op == "count_alarms":
        return f"count({node['severity']} alarms)"
    if op == "count_bars_above":
        return f"count(bars > {render_program(node['value'])})"
    if op == "rank_bar":
        return f"{'argmax' if node.get('order', 'max') == 'max' else 'argmin'}(bars)"
    if op == "gauge_zone":
        return "zone(gauge)"
    if op == "threshold_check":
        return f"peak({node['series']}) vs limit"
    if op == "compare":
        return f"({render_program(node['lhs'])} {node['test']} {render_program(node['rhs'])})"
    if op == "eq":
        return f"({render_program(node['lhs'])} == {render_program(node['rhs'])})"
    if op == "if":
        return f"if {render_program(node['cond'])}: {render_program(node['then'])} else {render_program(node['else'])}"
    return op


def pixel_value(node: dict[str, Any], read: Callable[[str, dict[str, Any]], Any]) -> Any:
    """Evaluate a program through a reader interface.

    ``read(op, node)`` must implement read_bar, line_peak, count_lights,
    lights_off, count_alarms, count_bars_above, rank_bar, gauge_zone,
    threshold_check; everything else is structural and handled here.
    """
    op = node["op"]
    if op == "const":
        return node["value"]
    if op in ("compare", "eq"):
        a = pixel_value(node["lhs"], read)
        b = pixel_value(node["rhs"], read)
        return (a == b) if op == "eq" else (a > b if node["test"] == ">" else a < b)
    if op == "if":
        return pixel_value(node["then"] if pixel_value(node["cond"], read) else node["else"], read)
    return read(op, node)


def spec_value_str(v: Any) -> str:
    return str(int(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def prune_answers(node: dict[str, Any], spec: DashboardSpec) -> list[str]:
    """Answers the shortcut programs give, as strings, for the G7 check."""
    return [spec_value_str(spec_value(p, spec)) for p in prune(node, spec)]


def depth(node: dict[str, Any]) -> int:
    op = node["op"]
    if op == "if":
        return 1 + max(depth(node["cond"]), depth(node["then"]), depth(node["else"]))
    if op in ("compare", "eq"):
        return 1 + max(depth(node["lhs"]), depth(node["rhs"]))
    if op == "count_bars_above":
        return 1 + depth(node["value"])
    return 1


def signature(node: dict[str, Any]) -> str:
    """Stable identity of a program shape, for facet reporting."""
    return render_program(copy.deepcopy(node))
