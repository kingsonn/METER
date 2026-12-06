"""Render every number the docs quote from the bundle itself.

The docs are the place a lab checks a claim against a file, so no count in them is
typed by hand. This script reads ``public/data/run.json`` and rewrites the text
between ``<!-- generated:NAME -->`` and ``<!-- end:NAME -->`` in README.md and
``docs/``. ``--check`` recomputes the same text and fails when a file drifted, so a
stale table is a red test, not a typo someone has to notice.

Reason: the numbers a reader trusts most (items, scenes, variant share, accuracy)
are exactly the ones that move on every rebuild.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "public" / "data" / "run.json"
DOC_FILES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]


def n(value: Any) -> str:
    """An integer with thousands separators, or the value unchanged."""
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.{digits}f}%"


def table(head: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def block_headline(b: dict) -> str:
    run = b["run"]
    total = len(b["tasks"])
    variant = total - sum(1 for t in b["tasks"] if t["split"] == "in-distribution")
    return (
        f"METER ships **{n(run['admitted'])} items** across **{n(run['scenes']['n'])} dashboard "
        f"images**, **{n(run['pairs'])} minimal-edit twin pairs**, **{n(run['abstain_items'])} "
        f"abstention items in {n(run['abstain_items'] // 2)} units**, and **{n(variant)} variant "
        f"items ({pct(variant / total)})** built from {n(run['specs'])} specs by seed "
        f"{run['seed']}."
    )


def block_verification(b: dict) -> str:
    run = b["run"]
    tier = run["tier_a"]
    fault = run["fault"]
    dup = run["duplicates"]
    rows = [
        ["Tier A vs pixel oracle: compared", n(tier["compared"])],
        ["  agree with the oracle", f"{n(tier['agree'])} ({pct(tier['agree'] / tier['compared'])})"],
        ["  disagree — the item does not ship", n(tier["differs"])],
        ["  render unreadable — counted apart", n(tier["unreadable"])],
        ["Tier A sample", f"{pct(tier['coverage'])} of shipped tasks ({n(tier['compared'] + tier['not_covered'])} tasks from specs whose seed % 4 == 0)"],
        ["Tier A limitation", "it reads only the panel hint and the axis frame, so it is a cross-check, not a re-implementation of the renderer"],
        ["Fault injections detected", f"{n(fault['detected'])}/{n(fault['mutations'])} ({pct(fault['detection_rate'])})"],
        ["Clean controls unchanged", f"{n(fault['clean_checks'])} ({pct(fault['clean_agreement'])})"],
        ["Cross-scene duplicate scenes admitted", n(dup["cross_scene_pairs"])],
        ["Same-scene sibling pairs (by design)", n(dup["sibling_pairs"])],
        ["Minimal-edit pairs published", n(dup["published_pairs"])],
    ]
    return table(["Verification", "Result"], rows)


def block_pack(b: dict) -> str:
    run = b["run"]
    scenes = run["scenes"]
    per = scenes["per_scene"]
    rows = [
        ["Pack id", f"`{run['pack']['id']}`"],
        ["Generator hash", f"`{run['pack']['generator_sha256']}`"],
        ["Seed", n(run["seed"])],
        ["Specs generated", n(run["specs"])],
        ["Items published", n(run["admitted"])],
        ["Scenes (one dashboard image each)", n(scenes["n"])],
        ["Images published", n(run["images"])],
        ["Items per scene (min / median / p90 / max)", f"{per['min']} / {per['p50']} / {per['p90']} / {per['max']}"],
        ["Minimal-edit twin pairs", n(run["pairs"])],
        ["Abstention units (two items each)", n(run["abstain_items"] // 2)],
        ["Sealed holdout", f"{n(run['holdout']['n_items'])} items from {n(run['holdout']['n_specs'])} specs"],
        ["Human audit sheet", f"{n(run['audit']['n'])} items"],
        ["Image size", f"{run['image_size'][0]}×{run['image_size'][1]} px"],
    ]
    return table(["Measure", "Value"], rows)


def block_funnel(b: dict) -> str:
    run = b["run"]
    rows = [
        ["specs", n(run["specs"]), n(run["specs"]), "typed world spec per scene"],
        ["candidates", n(run["specs"]), n(run["candidates"]), "questions compiled from each spec"],
        ["admitted", n(run["candidates"]), n(run["admitted"]), f"yield {pct(run['yield'])}"],
        ["renders", "—", n(run["images_rendered"]), "clean render plus one per variant scene"],
        ["published images", n(run["images_rendered"]), n(run["images"]), "one per published scene"],
    ]
    return table(["Stage", "In", "Out", "Note"], rows)


def block_gates(b: dict) -> str:
    rows = []
    for gate in b["gates"]:
        rows.append([gate["id"], gate["name"], gate["detail"], n(gate["rejected"])])
    rows.append(["—", "**Total rejected**", f"{n(b['run']['rejected_total'])} of {n(b['run']['candidates'])} candidates", ""])
    return table(["Gate", "Name", "What it refuses", "Rejected"], rows)


def block_mix(b: dict) -> str:
    items: dict[str, int] = {}
    scenes: dict[str, set[str]] = {}
    for task in b["tasks"]:
        items[task["split"]] = items.get(task["split"], 0) + 1
        scenes.setdefault(task["split"], set()).add(task["scene_id"])
    declared = b["run"]["mix"]["declared"]
    total_items = len(b["tasks"])
    total_scenes = b["run"]["scenes"]["n"]
    rows = []
    for split in ("in-distribution", "field-conditions", "annotation-off", "layout-shift", "axis-shift"):
        share = declared.get(split)
        share_text = pct(share) if share is not None else f"{pct(1 - sum(declared.values()))} (remainder)"
        rows.append([
            split,
            share_text,
            n(len(scenes.get(split, ()))),
            n(items.get(split, 0)),
            pct(items.get(split, 0) / total_items),
        ])
    rows.append(["**variant total**", pct(b["run"]["mix"]["variant_target"]), n(total_scenes - len(scenes.get("in-distribution", ()))), n(total_items - items.get("in-distribution", 0)), pct((total_items - items.get("in-distribution", 0)) / total_items)])
    return table(["Axis", "Declared share of scenes", "Scenes", "Items", "Share of items"], rows)


def block_archetypes(b: dict) -> str:
    rows_count: dict[str, int] = {}
    capability: dict[str, str] = {}
    answer_type: dict[str, str] = {}
    for task in b["tasks"]:
        name = task["archetype"]
        rows_count[name] = rows_count.get(name, 0) + 1
        capability[name] = task["capability"]
        answer_type[name] = task["answer_type"]
    rows = [[name, n(count), answer_type[name], capability[name]] for name, count in sorted(rows_count.items(), key=lambda kv: -kv[1])]
    return table(["Archetype", "Items", "Answer type", "Capability"], rows)


def block_measurement(b: dict) -> str:
    ev = b["run"]["eval"]
    rows = []
    for arm in [*ev["models"], *ev["baselines"]]:
        rows.append([
            f"`{arm['model']}`",
            "text-only" if arm.get("mode") == "text-only" else "image",
            arm["prompt_version"],
            n(arm["n"]),
            n(arm.get("n_scenes", 0)),
            f"{n(arm['correct'])}/{n(arm['n'])}",
            pct(arm["accuracy"]),
            f"{pct(arm['ci_low'])}–{pct(arm['ci_high'])}",
            n(arm.get("median_latency_ms") or 0),
        ])
    gate = ev["shipping_gate"]
    verdict = "passed" if gate["passed"] else f"blocked by {', '.join(gate['blocked_by'])}"
    body = table(["Model", "Arm", "Prompt", "Items", "Scenes", "Correct", "Accuracy", "95% CI", "Median ms"], rows)
    return (
        f"{body}\n\nShipping gate (image ≥ {pct(gate['min_accuracy'])}, text-only ≤ "
        f"{pct(gate['max_text_only_accuracy'])}): **{verdict}**."
    )


def block_capability(b: dict) -> str:
    ev = b["run"]["eval"]
    if not ev["models"]:
        return "_No model has been scored on this pack yet._"
    model = ev["models"][0]
    baseline = next((x for x in ev["baselines"] if x["model"] == model["model"]), None)
    base_rows = {row["name"]: row for row in (baseline or {}).get("by_capability", [])}
    rows = []
    for cell in model["by_capability"]:
        base = base_rows.get(cell["name"])
        rows.append([
            cell["name"],
            n(cell["n"]),
            pct(cell["accuracy"]),
            f"{pct(cell['ci_low'])}–{pct(cell['ci_high'])}",
            pct(base["accuracy"]) if base else "—",
        ])
    return table(["Capability", "Items", "Image accuracy", "95% CI", "Text-only"], rows)


def block_splits(b: dict) -> str:
    ev = b["run"]["eval"]
    if not ev["models"]:
        return "_No model has been scored on this pack yet._"
    model = ev["models"][0]
    rows = []
    for cell in model["by_split"]:
        rows.append([cell["name"], n(cell["n"]), pct(cell["accuracy"]), f"{pct(cell['ci_low'])}–{pct(cell['ci_high'])}"])
    return table(["Split", "Items", "Image accuracy", "95% CI"], rows)


def block_abstain(b: dict) -> str:
    ev = b["run"]["eval"]
    if not ev["models"]:
        return "_No model has been scored on this pack yet._"
    abstain = ev["models"][0]["abstain"]
    rows = []
    totals = {"n": 0, "both_correct": 0, "false_answer": 0, "blind_refusal": 0, "both_wrong": 0}
    for name, cell in sorted(abstain["by_condition"].items()):
        rows.append([name, n(cell["n"]), n(cell["both_correct"]), n(cell["false_answer"]), n(cell["blind_refusal"]), n(cell["both_wrong"]), pct(cell["unit_accuracy"])])
        for key in totals:
            totals[key] += cell.get(key, 0)
    rows.append(["**all units**", n(abstain["n"]), n(totals["both_correct"]), n(totals["false_answer"]), n(totals["blind_refusal"]), n(totals["both_wrong"]), pct(abstain["unit_accuracy"])])
    return table(["Condition", "Units", "Both correct", "Answered blind", "Refused both", "Both wrong", "Unit accuracy"], rows)


def block_pairs(b: dict) -> str:
    ev = b["run"]["eval"]
    if not ev["models"]:
        return "_No model has been scored on this pack yet._"
    pairs = ev["models"][0]["pairs"]
    rows = [
        ["Twin pairs in the scored sample", n(pairs["n"])],
        ["Pairs where both halves were answered correctly", n(pairs["both_correct"])],
        ["Pairs that flipped on the edit", f"{n(pairs['flipped'])} ({pct(pairs['flip_rate'])})"],
        ["Flip-rate 95% CI", f"{pct(pairs['flip_ci_low'])}–{pct(pairs['flip_ci_high'])}"],
        ["Pairs with the identical answer on both halves", n(pairs["same_answer"])],
    ]
    return table(["Pair measure", "Value"], rows)


def block_audit(b: dict) -> str:
    grade = (b["run"].get("audit") or {}).get("grade")
    if not grade:
        return "_The blind audit is sealed but not graded: no judge has filled the sheet yet._"
    per = grade["per_judge"]
    rows = [
        ["Items audited (one per archetype)", n(grade["n_items"])],
        ["Rows judged", n(grade["judged"])],
        [
            "Judge 1",
            f"{n(per['judge_answer_1']['correct'])}/{n(per['judge_answer_1']['n'])} "
            f"({pct(per['judge_answer_1']['accuracy'])})",
        ],
        [
            "Judge 2",
            f"{n(per['judge_answer_2']['correct'])}/{n(per['judge_answer_2']['n'])} "
            f"({pct(per['judge_answer_2']['accuracy'])})",
        ],
        ["Agreement between the two judges", pct(grade["agreement"])],
        ["Human ceiling (the weaker judge)", pct(grade["human_ceiling"])],
        [
            "Misses by cause",
            ", ".join(f"{k} {v}" for k, v in grade["causes"].items()) or "none",
        ],
        ["Items its own pixel cross-check called unreadable", n(len(grade["contested"]))],
        ["Graded sheet", f"`{grade['sheet']['name']}`, sha256 `{grade['sheet']['sha256'][:12]}…`"],
    ]
    return table(["Blind audit", "Result"], rows)


BLOCKS: dict[str, Callable[[dict], str]] = {
    "headline": block_headline,
    "pack": block_pack,
    "verification": block_verification,
    "funnel": block_funnel,
    "gates": block_gates,
    "mix": block_mix,
    "archetypes": block_archetypes,
    "measurement": block_measurement,
    "capability": block_capability,
    "splits": block_splits,
    "abstain": block_abstain,
    "pairs": block_pairs,
    "audit": block_audit,
}

BEGIN = "<!-- generated:{name} -->"
END = "<!-- end:{name} -->"


def load_bundle() -> dict:
    return json.loads(BUNDLE.read_text())


def render(name: str, bundle: dict) -> str:
    if name not in BLOCKS:
        raise KeyError(f"unknown docs block {name!r}; known: {', '.join(sorted(BLOCKS))}")
    return BLOCKS[name](bundle)


def rewrite(text: str, bundle: dict) -> tuple[str, list[tuple[str, str]]]:
    """Return (new text, [(block name, old body)]) for every marker pair in text."""
    found: list[tuple[str, str]] = []
    out = text
    for name in BLOCKS:
        begin, end = BEGIN.format(name=name), END.format(name=name)
        start = out.find(begin)
        if start < 0:
            continue
        stop = out.find(end, start)
        if stop < 0:
            raise ValueError(f"{name}: opening marker without a closing {end}")
        old = out[start + len(begin):stop].strip("\n")
        found.append((name, old))
        new = f"{begin}\n\n{render(name, bundle)}\n\n{end}"
        out = out[:start] + new + out[stop + len(end):]
    return out, found


def scan(bundle: dict) -> tuple[dict[Path, list[str]], set[str]]:
    """Files that drifted, and the blocks each file uses."""
    drift: dict[Path, list[str]] = {}
    used: set[str] = set()
    for path in DOC_FILES:
        if not path.exists():
            continue
        text = path.read_text()
        if "generated:" not in text:
            continue
        new, found = rewrite(text, bundle)
        used.update(name for name, _ in found)
        if new != text:
            drift[path] = [name for name, _ in found]
    return drift, used


def main(argv: list[str]) -> int:
    write = "--write" in argv
    bundle = load_bundle()
    if write:
        changed = []
        for path in DOC_FILES:
            if not path.exists():
                continue
            text = path.read_text()
            if "generated:" not in text:
                continue
            new, _ = rewrite(text, bundle)
            if new != text:
                path.write_text(new)
                changed.append(path.relative_to(ROOT).as_posix())
        print(f"docs numbers: {len(changed)} file(s) rewritten")
        for path in changed:
            print(f"  {path}")
        return 0

    drift, used = scan(bundle)
    if drift:
        print("docs numbers: stale tables (run `python3 scripts/docs_numbers.py --write`)")
        for path, names in sorted(drift.items()):
            print(f"  {path.relative_to(ROOT).as_posix()}: {', '.join(names)}")
        return 1
    print(f"docs numbers: {len(used)} block(s) match the bundle ({', '.join(sorted(used))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
