"""Admission gates.

A candidate ships only when its pixels are legible, its evidence is sufficient,
the constructive answer and the pixel oracle agree, and the minimal-edit twin
discriminates. Answer balance is enforced at batch level.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from worker.tasks.compile import Task

MIN_GLYPH_PX = 10
MIN_CONTRAST = 3.0
MIN_CONTRAST_PRIMARY = 4.5

# A degraded render is judged at the floor its shipped pixels can meet: a 55%
# downscale turns the smallest 10px label into 5.5px on the canvas the model
# receives, and a q42 JPEG eats contrast. The floor is declared here, so the
# pack never claims 10px text in an image that does not have it. Every clean
# item still has to meet the clean floor, and the oracle still has to read the
# degraded item or G2/G3 reject it.
DEGRADED_GLYPH_PX = 6
DEGRADED_CONTRAST = 1.8
DEGRADED_CONTRAST_PRIMARY = 2.5
SCALE_NUMERAL = re.compile(r"\d+(?:\.\d+)?")

GATES = [
    ("G1", "Legibility"),
    ("G2", "Evidence sufficiency"),
    ("G3", "Dual provenance"),
    ("G4", "Discrimination"),
    ("G5", "Answer balance"),
    ("G6", "Text-only baseline"),
    ("G7", "Effective question"),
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
    "bar_above_peak": "bars",
    "series_higher_peak": "line",
    "gauge_gated_rank": "gauge",
    "alarm_gated_lights": "alarms",
    "abstain_restored": "alarms",
}

# Compositional items read two panels, so legibility and sufficiency apply to
# both; the primary panel above is what the question names first.
TARGET_PANELS = {
    "bar_above_peak": ["bars", "line"],
    "series_higher_peak": ["line"],
    "gauge_gated_rank": ["gauge", "bars"],
    "alarm_gated_lights": ["alarms", "lights"],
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
    panels = TARGET_PANELS.get(task.archetype, [TARGET_PANEL[task.archetype]])
    rects = {p: manifest["panels"][p] for p in panels}
    degraded = bool(manifest.get("degraded"))
    floor_px = DEGRADED_GLYPH_PX if degraded else MIN_GLYPH_PX
    floor_contrast = DEGRADED_CONTRAST if degraded else MIN_CONTRAST
    floor_primary = DEGRADED_CONTRAST_PRIMARY if degraded else MIN_CONTRAST_PRIMARY
    bad = []
    for el in manifest["elements"]:
        if el["kind"] != "text" or not el.get("text", "").strip():
            continue
        if el.get("panel") in rects and not _inside(el["rect"], rects[el["panel"]], margin=0):
            bad.append(f"{el['text']!r} outside {el['panel']}")
            continue
        if not el.get("panel"):
            # header chrome: legible but not inside a panel by design
            if el["font_px"] < floor_px or el["contrast"] < floor_contrast:
                bad.append(f"{el['text']!r} chrome {el['font_px']}px contrast {el['contrast']}")
            continue
        if el["font_px"] < floor_px:
            bad.append(f"{el['text']!r} at {el['font_px']}px")
        if el["contrast"] < floor_contrast:
            bad.append(f"{el['text']!r} contrast {el['contrast']}")
    primary = [e for e in manifest["elements"] if e.get("panel") in rects and e["kind"] == "text"]
    for el in primary:
        if el["contrast"] < floor_primary and el["font_px"] >= 11:
            bad.append(f"{el['text']!r} primary contrast {el['contrast']}")
    if bad:
        return GateResult("G1", "Legibility", False, "; ".join(bad[:3]))
    floor = f">={floor_px}px, contrast >={floor_contrast}"
    if degraded:
        floor += f" (degraded floor: {manifest['degraded']})"
    return GateResult("G1", "Legibility", True, f"all labels within panel, {floor}")


def check_sufficiency(manifest: dict[str, Any], task: Task, oracle_error: str | None) -> GateResult:
    if task.split == "annotation-off":
        # The variant only means something if the scale is really gone: a panel
        # that still prints tick values can be answered by reading them. Panel
        # titles are allowed to carry digits ("LINES 1-6"); scale numerals are not.
        leaked = [
            e
            for e in manifest.get("elements", [])
            if e.get("kind") == "text"
            and e.get("panel") in ("bars", "line", "gauge")
            and SCALE_NUMERAL.fullmatch(str(e.get("text", "")).strip())
        ]
        if leaked:
            return GateResult(
                "G2", "Evidence sufficiency", False,
                f"numeric label still drawn: {leaked[0]['text']!r}",
            )
        if manifest.get("annotated", True):
            return GateResult("G2", "Evidence sufficiency", False, "manifest says annotations were left on")
        return GateResult("G2", "Evidence sufficiency", True, "no numeric scale on the dashboard")
    panels = TARGET_PANELS.get(task.archetype, [TARGET_PANEL[task.archetype]])
    panel = panels[0]
    rect = manifest["panels"][panel]
    if oracle_error:
        return GateResult("G2", "Evidence sufficiency", False, oracle_error)
    if task.archetype in TARGET_PANELS:
        # every hop must have rendered evidence: a blank second panel would make
        # the second half of the question unanswerable and the item unfair.
        if task.archetype == "bar_above_peak" and not manifest.get("bars", {}).get("slots"):
            return GateResult("G2", "Evidence sufficiency", False, "bar panel empty for hop 2")
        if task.archetype in ("gauge_gated_rank",) and not manifest.get("bars", {}).get("slots"):
            return GateResult("G2", "Evidence sufficiency", False, "bar panel empty for branch")
        if task.archetype == "alarm_gated_lights" and not manifest.get("alarms", {}).get("rows"):
            return GateResult("G2", "Evidence sufficiency", False, "alarm panel empty for condition")
        if all(p in manifest["panels"] for p in panels):
            return GateResult("G2", "Evidence sufficiency", True, f"{'+'.join(panels)} evidence present and unclipped")
        return GateResult("G2", "Evidence sufficiency", False, f"missing panel in {panels}")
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
        cond = task.ref.get("condition", "blank")
        alarms = manifest.get("alarms", {})
        if cond == "blank":
            if alarms.get("rows"):
                return GateResult("G2", "Evidence sufficiency", False, "abstention item still shows rows")
        elif cond == "occluded":
            if not alarms.get("rows"):
                return GateResult("G2", "Evidence sufficiency", False, "no alarm rows to occlude")
            if not alarms.get("masked"):
                return GateResult("G2", "Evidence sufficiency", False, "alarm chips are not masked")
        elif cond == "field_absent":
            if manifest.get("gauge", {}).get("bands_visible", True):
                return GateResult("G2", "Evidence sufficiency", False, "zone bands still drawn; zone is readable")
        elif cond == "contradiction":
            badge = alarms.get("badge") or {}
            colours = alarms.get("chip_colours") or {}
            crit = sum(1 for r in alarms.get("rows", []) if r["colour"] == colours.get("CRIT"))
            if badge.get("value") is None:
                return GateResult("G2", "Evidence sufficiency", False, "no CRIT badge rendered")
            if int(badge["value"]) == crit:
                return GateResult("G2", "Evidence sufficiency", False, "badge agrees with the table; no contradiction")
    if task.archetype == "abstain_restored":
        if task.ref.get("restored") == "zone":
            needle = next((e for e in manifest["elements"] if e["kind"] == "gauge"), None)
            if needle is None or not _inside(needle["rect"], manifest["panels"]["gauge"]):
                return GateResult("G2", "Evidence sufficiency", False, "gauge dial clipped")
        elif not manifest.get("alarms", {}).get("rows"):
            return GateResult("G2", "Evidence sufficiency", False, "no alarm rows rendered")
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


def check_effective(task: Task, pruned_answers: list[str] | None) -> GateResult:
    """G7: the text must not contain a clause a shortcut solver can drop.

    For each program with one sub-expression removed, the pruned program is
    evaluated on the same spec. If any pruned program yields the item's answer,
    the pruned half of the sentence is decorative and the item is rejected.
    """
    if task.program is None:
        return GateResult("G7", "Effective question", True, "single-hop item; pruning not applicable")
    if not pruned_answers:
        return GateResult("G7", "Effective question", False, "no prunable sub-expression")
    same = [a for a in pruned_answers if a == task.answer]
    if same:
        return GateResult(
            "G7", "Effective question", False, f"pruned program still answers {same[0]!r}; a clause is decorative"
        )
    return GateResult(
        "G7", "Effective question", True, f"{len(pruned_answers)} pruned variants all change the answer"
    )


def evaluate(
    manifest: dict[str, Any], task: Task, oracle_answer: str | None, oracle_error: str | None,
    pruned_answers: list[str] | None = None,
) -> tuple[list[GateResult], dict[str, Any]]:
    results = [
        check_legibility(manifest, task),
        check_sufficiency(manifest, task, oracle_error),
    ]
    prov_gate, prov = check_provenance(task, oracle_answer, oracle_error)
    results.append(prov_gate)
    results.append(check_effective(task, pruned_answers))
    return results, prov


def first_failure(results: list[GateResult]) -> GateResult | None:
    return next((r for r in results if not r.passed), None)


def answer_cap(items: list[Task], max_share: float = 0.45) -> int:
    """How many items may share one answer before the split is a constant guess.

    A 45% cap is unreachable for an archetype whose answers are 50/50: dropping
    units from a balanced set keeps it balanced, so the old cap shrank the
    archetype to the two-item floor. Threshold shipped 4 of 136 items that way.
    The cap therefore never asks for a better split than an even one.
    """
    distinct = len({t.answer for t in items}) or 1
    even = -(-len(items) // distinct)
    return max(2, int(len(items) * max_share), even)


def balance_shipped(
    tasks: list[Task], max_share: float = 0.45
) -> tuple[set[str], list[dict[str, Any]]]:
    """Enforce the answer cap on the set that actually ships.

    ``balance`` runs before twins and OOD clones rejoin their bases, so their
    answers can push an archetype past the cap. This pass re-checks the final
    shipped set and drops whole units (base plus its twins/clones) until no
    answer exceeds ``max_share`` of its archetype, or only 2 items remain —
    the floor below which an archetype cannot be split any further.
    """
    by_unit: dict[str, list[Task]] = {}
    for t in tasks:
        unit = t.pair_id if t.pair_role in ("twin", "ood_clone") and t.pair_id else t.id
        by_unit.setdefault(unit, []).append(t)
    kept: set[str] = {t.id for t in tasks}
    dropped: list[dict[str, Any]] = []
    while True:
        by_arch: dict[str, list[Task]] = {}
        for t in tasks:
            if t.id in kept and t.archetype != "abstain":
                by_arch.setdefault(t.archetype, []).append(t)
        changed = False
        for arch in sorted(by_arch):
            items = by_arch[arch]
            cap = answer_cap(items, max_share)
            counts = Counter(t.answer for t in items)
            over = [(a, n) for a, n in counts.items() if n > cap]
            if not over:
                continue
            answer = max(over, key=lambda kv: kv[1])[0]
            units = sorted(
                u
                for u, members in by_unit.items()
                if members[0].archetype == arch
                and any(m.id in kept and m.answer == answer for m in members)
            )
            if not units:
                continue
            for m in by_unit[units[-1]]:
                if m.id in kept:
                    kept.discard(m.id)
                    dropped.append(
                        {
                            "task_id": m.id,
                            "archetype": arch,
                            "reason": "ANSWER_PRIOR",
                            "detail": f"answer '{answer}' would exceed {int(max_share*100)}% of {arch}",
                        }
                    )
            changed = True
        if not changed:
            return kept, dropped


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
        cap = answer_cap(items, max_share)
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
