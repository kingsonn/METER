"""Admission gates.

A candidate ships only when its pixels are legible, its evidence is sufficient,
the constructive answer and the pixel oracle agree, and the minimal-edit twin
discriminates. Answer balance is enforced at batch level.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from worker.tasks.compile import Task

MIN_GLYPH_PX = 10
MIN_CONTRAST = 3.0
MIN_CONTRAST_PRIMARY = 4.5

GATES = [
    ("G1", "Legibility"),
    ("G2", "Evidence sufficiency"),
    ("G3", "Dual provenance"),
    ("G4", "Discrimination"),
    ("G5", "Answer balance"),
    ("G6", "Text-only baseline"),
]


@dataclass
class GateResult:
    gate: str
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"gate": self.gate, "name": self.name, "passed": self.passed, "detail": self.detail}


TARGET_PANEL = {
    "bar_read": "bars",
    "bar_rank": "bars",
    "gauge_zone": "gauge",
    "light_count": "lights",
    "alarm_count": "alarms",
    "line_peak": "line",
    "threshold": "line",
    "abstain": "alarms",
}


def _inside(rect: list[float], panel: list[float], margin: float = 2.0) -> bool:
    """rect is an absolute bbox [x1,y1,x2,y2]; panel is [x,y,w,h]."""
    x, y, w, h = panel
    rx1, ry1, rx2, ry2 = rect
    return (
        rx1 >= x - margin
        and ry1 >= y - margin
        and rx2 <= x + w + margin
        and ry2 <= y + h + margin
    )


def check_legibility(manifest: dict[str, Any], task: Task) -> GateResult:
    panel = TARGET_PANEL[task.archetype]
    rect = manifest["panels"][panel]
    bad = []
    for el in manifest["elements"]:
        if el["kind"] != "text" or not el.get("text", "").strip():
            continue
        if el.get("panel") == panel and not _inside(el["rect"], rect, margin=0):
            bad.append(f"{el['text']!r} outside {panel}")
            continue
        if not el.get("panel"):
            # header chrome: legible but not inside a panel by design
            if el["font_px"] < MIN_GLYPH_PX or el["contrast"] < MIN_CONTRAST:
                bad.append(f"{el['text']!r} chrome {el['font_px']}px contrast {el['contrast']}")
            continue
        if el["font_px"] < MIN_GLYPH_PX:
            bad.append(f"{el['text']!r} at {el['font_px']}px")
        if el["contrast"] < MIN_CONTRAST:
            bad.append(f"{el['text']!r} contrast {el['contrast']}")
    primary = [e for e in manifest["elements"] if e.get("panel") == panel and e["kind"] == "text"]
    for el in primary:
        if el["contrast"] < MIN_CONTRAST_PRIMARY and el["font_px"] >= 11:
            bad.append(f"{el['text']!r} primary contrast {el['contrast']}")
    if bad:
        return GateResult("G1", "Legibility", False, "; ".join(bad[:3]))
    return GateResult("G1", "Legibility", True, "all labels within panel, >=10px, contrast >=3.0")


def check_sufficiency(manifest: dict[str, Any], task: Task, oracle_error: str | None) -> GateResult:
    panel = TARGET_PANEL[task.archetype]
    rect = manifest["panels"][panel]
    if oracle_error:
        return GateResult("G2", "Evidence sufficiency", False, oracle_error)
    if task.archetype in ("bar_read", "bar_rank"):
        if not manifest.get("bars", {}).get("slots"):
            return GateResult("G2", "Evidence sufficiency", False, "no bar slots rendered")
        if task.archetype == "bar_read":
            slot = next((s for s in manifest["bars"]["slots"] if s["label"] == task.ref["bar"]), None)
            if slot is None:
                return GateResult("G2", "Evidence sufficiency", False, f"bar {task.ref['bar']} missing")
            sx, sy, sw = slot["slot"]
            pl = manifest["bars"]["plot"]
            if sx < pl[0] or sx + sw > pl[2]:
                return GateResult("G2", "Evidence sufficiency", False, "bar slot clipped by plot edge")
    if task.archetype == "gauge_zone":
        needle = next((e for e in manifest["elements"] if e["kind"] == "gauge"), None)
        if needle is None or not _inside(needle["rect"], rect):
            return GateResult("G2", "Evidence sufficiency", False, "gauge dial clipped")
    if task.archetype == "alarm_count":
        if not manifest.get("alarms", {}).get("rows"):
            return GateResult("G2", "Evidence sufficiency", False, "no alarm rows rendered")
    if task.archetype == "abstain":
        if manifest.get("alarms", {}).get("rows"):
            return GateResult("G2", "Evidence sufficiency", False, "abstention item still shows rows")
    return GateResult("G2", "Evidence sufficiency", True, f"{panel} evidence present and unclipped")


def check_provenance(task: Task, oracle_answer: str | None, oracle_error: str | None) -> tuple[GateResult, dict[str, Any]]:
    if oracle_error or oracle_answer is None:
        return (
            GateResult("G3", "Dual provenance", False, oracle_error or "oracle returned nothing"),
            {"constructed": task.answer, "oracle": None, "delta": None, "agrees": False},
        )
    if task.answer_type == "number":
        delta = abs(float(oracle_answer) - float(task.answer))
        tol = max(task.tolerance or 0.0, 0.001)
        ok = delta <= tol
        prov = {
            "constructed": task.answer,
            "oracle": oracle_answer,
            "delta": round(delta, 2),
            "agrees": ok,
        }
        detail = f"constructed {task.answer} / oracle {oracle_answer} / delta {delta:.2f} (tol {tol})"
    else:
        ok = oracle_answer == task.answer
        prov = {
            "constructed": task.answer,
            "oracle": oracle_answer,
            "delta": 0 if ok else None,
            "agrees": ok,
        }
        detail = f"constructed {task.answer} / oracle {oracle_answer}"
    return GateResult("G3", "Dual provenance", ok, detail), prov


def evaluate(
    manifest: dict[str, Any], task: Task, oracle_answer: str | None, oracle_error: str | None
) -> tuple[list[GateResult], dict[str, Any]]:
    results = [
        check_legibility(manifest, task),
        check_sufficiency(manifest, task, oracle_error),
    ]
    prov_gate, prov = check_provenance(task, oracle_answer, oracle_error)
    results.append(prov_gate)
    return results, prov


def first_failure(results: list[GateResult]) -> GateResult | None:
    return next((r for r in results if not r.passed), None)


def balance(tasks: list[Task], max_share: float = 0.45) -> tuple[list[Task], list[dict[str, Any]]]:
    """Keep each archetype's answers balanced so a constant guess cannot win.

    Abstention items are excluded by design: their correct answer is always
    "undetermined", and the controlled set is what proves the model abstains.
    """
    rejected: list[dict[str, Any]] = []
    by_arch: dict[str, list[Task]] = {}
    for t in tasks:
        by_arch.setdefault(t.archetype, []).append(t)
    keep: list[Task] = []
    for arch, items in by_arch.items():
        if arch == "abstain":
            keep.extend(items)
            continue
        counts = Counter(t.answer for t in items)
        cap = max(2, int(len(items) * max_share))
        seen: Counter[str] = Counter()
        for t in sorted(items, key=lambda t: t.id):
            if seen[t.answer] >= cap and counts[t.answer] > cap:
                rejected.append(
                    {
                        "task_id": t.id,
                        "archetype": arch,
                        "reason": "ANSWER_PRIOR",
                        "detail": f"answer '{t.answer}' would exceed {int(max_share*100)}% of {arch}",
                    }
                )
            else:
                seen[t.answer] += 1
                keep.append(t)
    return keep, rejected
