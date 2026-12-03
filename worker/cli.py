"""Build a run bundle: specs -> renders -> gates -> public JSON."""
from __future__ import annotations

import argparse
import json
import random
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from worker.gates.admission import GATES, balance, evaluate, first_failure
from worker.render.scene import H, W, render
from worker.tasks.compile import Task, abstain_task, compile_tasks
from worker.verify.inject import run_fault_injection
from worker.verify.oracles import OracleError, oracle_answer
from worker.world.spec import DashboardSpec, generate_spec, twin_spec

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"


def answer_for(spec: DashboardSpec, task: Task) -> str:
    t = task.archetype
    if t == "bar_read":
        item = next(b for b in spec.bars.items if b.label == task.ref["bar"])
        return str(int(round(item.value / 5) * 5))
    if t == "bar_rank":
        return max(spec.bars.items, key=lambda b: b.value).label
    if t == "gauge_zone":
        g = spec.gauge
        return "nominal" if g.value < g.nominal_max else ("warning" if g.value < g.warning_max else "critical")
    if t == "light_count":
        return str(sum(1 for l in spec.lights if l.on))
    if t == "alarm_count":
        return str(sum(1 for a in spec.alarms if a.severity == task.ref["severity"]))
    if t == "line_peak":
        return str(int(round(max(spec.line.series[0].values) / 5) * 5))
    if t == "threshold":
        return "above" if max(spec.line.series[0].values) > spec.line.threshold else "below"
    if t == "abstain":
        return "undetermined"
    raise ValueError(t)


def twin_for(spec: DashboardSpec, task: Task, seed: int) -> tuple[DashboardSpec, Task]:
    r = random.Random(seed * 104729 + 3)
    m = spec.model_copy(deep=True)
    t = task.archetype
    if t == "bar_read":
        idx = [b.label for b in m.bars.items].index(task.ref["bar"])
        v = m.bars.items[idx].value
        m.bars.items[idx].value = v + 25 if v <= 65 else v - 25
    elif t == "bar_rank":
        best = max(range(6), key=lambda i: m.bars.items[i].value)
        other = (best + 1) % 6
        m.bars.items[other].value = 95.0
        for i, b in enumerate(m.bars.items):
            if i != other and b.value >= 90:
                b.value = 80.0
    elif t == "gauge_zone":
        g = m.gauge
        cur = answer_for(m, task)
        if cur == "nominal":
            g.value = (g.nominal_max + g.warning_max) / 2
        elif cur == "warning":
            g.value = min(95.0, g.warning_max + 8)
        else:
            g.value = g.nominal_max / 2
    elif t == "light_count":
        m.lights[0].on = not m.lights[0].on
    elif t == "alarm_count":
        sev = task.ref["severity"]
        other_sev = "WARN" if sev == "CRIT" else "CRIT"
        idx = next((i for i, a in enumerate(m.alarms) if a.severity == sev), None)
        if idx is None:
            m.alarms[0].severity = sev  # type: ignore[assignment]
        else:
            m.alarms[idx].severity = other_sev  # type: ignore[assignment]
    elif t == "line_peak":
        top = max(m.line.series[0].values)
        vmax = m.line.max_value
        for factor in (1.5, 0.6, 1.9, 0.45):
            vals = [max(m.line.min_value, min(vmax, v * factor)) for v in m.line.series[0].values]
            if abs(max(vals) - top) > 0.1 * vmax:
                m.line.series[0].values = vals
                break
    elif t == "threshold":
        top = max(m.line.series[0].values)
        cur = answer_for(m, task)
        target = top * (0.8 if cur == "above" else 1.25)
        target = max(m.line.min_value + 2, min(m.line.max_value - 2, target))
        m.line.threshold = round(target / 5) * 5
    elif t == "abstain":
        m.blank_panel = None
    twin = task.model_copy(deep=True)
    twin.id = f"{task.id}-t"
    twin.spec_seed = m.seed
    twin.image_key = f"{task.image_key}-t"
    twin.pair_id = task.id
    twin.pair_role = "twin"
    twin.answer = answer_for(m, twin)
    return m, twin


def build(run_id: str, n_specs: int, run_seed: int, fault_seeds: int = 12) -> dict[str, Any]:
    rng = random.Random(run_seed)
    img_dir = PUBLIC / "runs" / run_id
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[dict[str, Any]] = []
    images: dict[str, tuple[bytes, dict[str, Any]]] = {}
    gate_fail: Counter[str] = Counter()
    rejects: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    gen_tasks: list[Task] = []

    for i in range(n_specs):
        seed = run_seed * 1000 + i
        spec = generate_spec(seed)
        png, manifest = render(spec)
        images[str(seed)] = (png, manifest)
        tasks = compile_tasks(spec, seed)

        # one minimal-edit twin per spec, on a task type that supports it
        pair_task = next((t for t in tasks if t.archetype in ("bar_read", "gauge_zone", "light_count", "alarm_count", "line_peak", "threshold")), tasks[0])
        twin_spec, twin_task = twin_for(spec, pair_task, seed + 1)
        pair_task.pair_id = twin_task.id
        pair_task.pair_role = "base"
        tp, tm = render(twin_spec)
        images[twin_task.image_key] = (tp, tm)
        pairs.append({"base": pair_task.id, "twin": twin_task.id, "archetype": pair_task.archetype})
        gen_tasks.append(twin_task)

        gen_tasks.extend(tasks)

        # abstention items: blank the alarm panel, and ship the answerable twin
        if i % 7 == 3:
            ab = abstain_task(spec, seed)
            blank_spec = spec.model_copy(deep=True)
            blank_spec.blank_panel = "alarms"
            images[ab.image_key] = render(blank_spec)
            gen_tasks.append(ab)
            countable = spec.model_copy(deep=True)
            countable.blank_panel = None
            ct = ab.model_copy(deep=True)
            ct.id = f"{ab.id}-t"
            ct.image_key = f"{ab.image_key}-t"
            ct.pair_id = ab.id
            ct.pair_role = "twin"
            ct.archetype = "alarm_count"
            ct.capability = "counting"
            ct.answer_type = "number"
            ct.tolerance = 0.0
            ct.answer = str(sum(1 for a in countable.alarms if a.severity == ab.ref["severity"]))
            images[ct.image_key] = render(countable)
            gen_tasks.append(ct)
            pairs.append({"base": ab.id, "twin": ct.id, "archetype": "abstain"})

    # gate every candidate
    for task in gen_tasks:
        png, manifest = images[task.image_key]
        oracle: str | None = None
        err: str | None = None
        try:
            oracle = oracle_answer(png, manifest, task)
        except OracleError as exc:
            err = str(exc)
        results, prov = evaluate(manifest, task, oracle, err)
        texts = [e for e in manifest["elements"] if e["kind"] == "text"]
        rec = {
            "id": task.id,
            "archetype": task.archetype,
            "capability": task.capability,
            "difficulty": task.difficulty,
            "question": task.question,
            "answer": task.answer,
            "answer_type": task.answer_type,
            "tolerance": task.tolerance,
            "image": f"/runs/{run_id}/{task.image_key}.png",
            "pair_id": task.pair_id,
            "pair_role": task.pair_role,
            "provenance": prov,
            "checks": [r.to_dict() for r in results],
            "registry": {
                "elements": len(manifest["elements"]),
                "labels": len(texts),
                "min_glyph_px": min((e["font_px"] for e in texts), default=0),
                "min_contrast": min((e["contrast"] for e in texts), default=0),
            },
            "status": "admitted",
        }
        fail = first_failure(results)
        if fail is not None:
            rec["status"] = "rejected"
            gate_fail[fail.gate] += 1
            rejects.append({"task_id": task.id, "archetype": task.archetype, "gate": fail.gate, "detail": fail.detail})
        else:
            candidates.append((task, rec))

    # twin discrimination: both members of a pair must agree with their own truth
    admitted_map = {t.id: (t, rec) for t, rec in candidates}
    drop: set[str] = set()
    for p in pairs:
        if p["base"] in admitted_map and p["twin"] in admitted_map:
            base_t, _ = admitted_map[p["base"]]
            twin_t, _ = admitted_map[p["twin"]]
            if base_t.answer == twin_t.answer:
                drop.update({p["base"], p["twin"]})
                gate_fail["G4"] += 2
                rejects.append(
                    {
                        "task_id": p["base"],
                        "archetype": p["archetype"],
                        "gate": "G4",
                        "detail": "twin did not change the answer",
                    }
                )

    kept_tasks = [t for t, rec in candidates if t.id not in drop]
    kept_recs = {rec["id"]: rec for t, rec in candidates if t.id not in drop}

    # answer balance per archetype — twins follow their base rather than being
    # re-sampled, so a pair is either shipped whole or not at all.
    base_tasks = [t for t in kept_tasks if t.pair_role != "twin"]
    twin_tasks = [t for t in kept_tasks if t.pair_role == "twin"]
    balanced, balance_rejects = balance(base_tasks)
    for br in balance_rejects:
        gate_fail["G5"] += 1
        rejects.append(
            {"task_id": br["task_id"], "archetype": br["archetype"], "gate": "G5", "detail": br["detail"]}
        )
    kept_ids = {t.id for t in balanced}
    kept_ids |= {t.id for t in twin_tasks if t.pair_id in kept_ids}
    balanced = [t for t in kept_tasks if t.id in kept_ids]
    for tid in kept_recs:
        if tid not in kept_ids:
            kept_recs[tid]["status"] = "rejected"

    tasks_out = [kept_recs[t.id] for t in balanced]
    tasks_out.sort(key=lambda r: (r["archetype"], r["difficulty"], r["id"]))

    for key, (png, _m) in images.items():
        if any(r["image"].endswith(f"/{key}.png") for r in tasks_out) or True:
            (img_dir / f"{key}.png").write_bytes(png)

    # fault injection on a sample of specs
    fault = run_fault_injection([run_seed * 1000 + i for i in range(fault_seeds)])

    by_arch = Counter(t["archetype"] for t in tasks_out)
    by_diff = Counter(t["difficulty"] for t in tasks_out)
    caps = Counter(t["capability"] for t in tasks_out)

    total = len(gen_tasks)
    admitted = len(tasks_out)
    gates = []
    for gid, name in GATES:
        if gid == "G6":
            gates.append(
                {
                    "id": gid,
                    "name": name,
                    "rejected": 0,
                    "detail": "measured after model run (text-only prompt)",
                }
            )
        else:
            gates.append({"id": gid, "name": name, "rejected": gate_fail.get(gid, 0), "detail": _gate_detail(gid)})

    bundle = {
        "run": {
            "id": run_id,
            "label": run_id.upper().replace("-", " "),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seed": run_seed,
            "specs": n_specs,
            "candidates": total,
            "admitted": admitted,
            "yield": round(admitted / total, 3) if total else 0.0,
            "oracle_agreement": round(
                sum(1 for t in tasks_out if t["provenance"]["agrees"]) / admitted, 3
            )
            if admitted
            else 0.0,
            "pairs": sum(1 for t in tasks_out if t.get("pair_role") == "base"),
            "abstain_items": by_arch.get("abstain", 0),
            "fault": fault,
            "eval": None,
            "baseline": None,
            "image_size": [W, H],
        },
        "gates": gates,
        "rejects": _reject_summary(rejects),
        "facets": {
            "archetypes": [{"name": k, "n": v} for k, v in by_arch.most_common()],
            "difficulties": [{"name": k, "n": v} for k, v in by_diff.most_common()],
            "capabilities": [{"name": k, "n": v} for k, v in caps.most_common()],
        },
        "tasks": tasks_out,
        "pairs": [p for p in pairs if p["base"] in kept_ids and p["twin"] in kept_ids],
        "rejected": [
            {"task_id": r["task_id"], "archetype": r["archetype"], "gate": r["gate"], "detail": r["detail"]}
            for r in rejects[:80]
        ],
    }
    write_bundle(bundle)
    return bundle


def _gate_detail(gid: str) -> str:
    return {
        "G1": "All labels >=10px, within panel, contrast >=3.0 (primary >=4.5)",
        "G2": "Target element present, unclipped, and the oracle can read it",
        "G3": "Constructed answer equals pixel-derived answer within tolerance",
        "G4": "Minimal-edit twin flips the answer",
        "G5": "No single answer exceeds 45% of its archetype",
        "G6": "Text-only accuracy must stay near chance",
    }.get(gid, "")


def _reject_summary(rejects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_gate: dict[str, list[dict[str, Any]]] = {}
    for r in rejects:
        by_gate.setdefault(r["gate"], []).append(r)
    out = []
    for gid in sorted(by_gate):
        items = by_gate[gid]
        out.append(
            {
                "gate": gid,
                "count": len(items),
                "examples": items[:4],
            }
        )
    return out


def write_bundle(bundle: dict[str, Any]) -> Path:
    path = PUBLIC / "data" / "run.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bundle, indent=1))
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description="Verity task factory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--run-id", default="run-07")
    b.add_argument("--specs", type=int, default=42)
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--fault-seeds", type=int, default=12)
    args = ap.parse_args()
    if args.cmd == "build":
        bundle = build(args.run_id, args.specs, args.seed, args.fault_seeds)
        r = bundle["run"]
        print(
            json.dumps(
                {
                    "run": r["id"],
                    "candidates": r["candidates"],
                    "admitted": r["admitted"],
                    "yield": r["yield"],
                    "oracle_agreement": r["oracle_agreement"],
                    "fault_detection": r["fault"]["detection_rate"],
                    "fault_clean": r["fault"]["clean_agreement"],
                    "gates": {g["id"]: g["rejected"] for g in bundle["gates"]},
                },
                indent=1,
            )
        )
        if r["fault"]["detection_rate"] < 0.95 or r["fault"]["clean_agreement"] < 1.0:
            raise SystemExit("fault-injection gate failed: quarantined")


if __name__ == "__main__":
    main()
