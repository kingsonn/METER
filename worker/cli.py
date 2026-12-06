"""Build a run bundle: specs -> renders -> gates -> public JSON."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from worker.gates.admission import GATES, balance, balance_shipped, evaluate, first_failure
from worker.mix import (
    ANNOTATION_OFF_ARCHETYPES,
    DEGRADE_KINDS,
    SCENE_SLOTS,
    VARIANT_ITEM_TARGET,
    VARIANT_MIX,
    VARIANT_SCENE_SHARE,
    plan_scene,
    scene_variation,
    variant_for,
)
from worker.render.scene import H, W, render
from worker.tasks.compile import ABSTAIN_CONDITIONS, Task, abstain_unit, compile_tasks
from worker.tasks import ir
from worker.audit import audit_ceiling, audit_sheet
from worker.verify.dedupe import dhash, hamming, near_duplicates
from worker.pack import pack_identity
from worker.verify.inject import run_fault_injection
from worker.verify.oracles import OracleError, oracle_answer
from worker.verify.tiera import oracle_answer_tier_a, tier_a_covered
from worker.world.spec import DashboardSpec, generate_spec, twin_spec

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"

# Bumped whenever a published field changes meaning or disappears; the app
# refuses a bundle newer than the one it was built against.
SCHEMA_VERSION = 2

# Scene identity. A scene is its own render; twins, restored abstention twins
# and degenerate copies are derived renders of it and never speak for it. Only
# clean scenes take part: a variant scene's pixels are not a substitute for a
# clean dashboard, and a clean scene must not be dropped because a degraded copy
# of another resembles it. The hash is
# 16x16 because at 8x8 the gradient hash separates layout families, not images:
# on run-08 distinct dashboards sat 2-4 bits apart (8003 and 8188 differ in every
# bar, series and alarm yet were called one image) while minimal edits ran to 42.
# At 16x16 an accidental re-render lands at 0-2 bits and two distinct clean
# renders never came closer than 17, so 8 fires on a repeat and on nothing else.
SCENE_HASH_SIZE = 16
SCENE_MAX_DISTANCE = 8

# A twin for about a third of the items: the paired panel is a measurement of
# its own, it is not what the headline accuracy rests on.
TWIN_PERCENT = 34


def stable_seed(text: str) -> int:
    """Process-independent seed for a task id.

    ``str.__hash__`` is salted per interpreter, so seeding generation from it
    made the shipped bundle depend on PYTHONHASHSEED. A digest is stable across
    processes and machines.
    """
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:4], "big")


def answer_for(spec: DashboardSpec, task: Task) -> str:
    from worker.tasks.ir import spec_answer

    if task.program is not None:
        return spec_answer(task.program, spec)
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


def twin_for(spec: DashboardSpec, task: Task, seed: int) -> tuple[DashboardSpec, Task, str]:
    """Minimal-edit twin: one field moved, the answer must flip.

    ``edit_kind`` records what the edit was, so the eval can report directional
    error separately for boundary edits (gauge moved 0.8 units across a zone
    edge, peak moved one gridline) and structural edits.
    """
    r = random.Random(seed * 104729 + 3)
    m = spec.model_copy(deep=True)
    t = task.archetype
    kind = "structural"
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
        if r.random() < 0.5:
            # boundary twin: cross the nearest zone edge by under one unit
            edge = g.nominal_max if cur == "nominal" else g.warning_max
            g.value = edge + 0.6 if cur != "critical" else edge - 0.6
            kind = "boundary"
        elif cur == "nominal":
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
        vmax = m.line.max_value
        step = max(5.0, (vmax - m.line.min_value) * 0.05)
        top = max(m.line.series[0].values)
        if r.random() < 0.5:
            # one gridline: the exact failure mode a marker-radius read makes
            vals = [max(m.line.min_value, min(vmax, v + step if top + step <= vmax else v - step)) for v in m.line.series[0].values]
            kind = "gridline"
        else:
            vals = [max(m.line.min_value, min(vmax, v * 1.5)) for v in m.line.series[0].values]
        m.line.series[0].values = vals
        if abs(max(vals) - int(round(top / 5) * 5)) < 5:
            m.line.series[0].values = [max(m.line.min_value, min(vmax, v * 1.7)) for v in m.line.series[0].values]
    elif t == "threshold":
        # Move the limit clear of the curve, with a visible gap. A limit that
        # lands on the peak renders an ambiguous crossing: the old clamp snapped
        # it onto the axis top, so the oracle still read "above" and the twin was
        # dropped by G3. When the curve has no headroom above it, the curve is
        # what moves.
        top = max(m.line.series[0].values)
        cur = answer_for(m, task)
        gap = max(5.0, 0.08 * (m.line.max_value - m.line.min_value))

        def snap(value: float) -> float:
            return max(m.line.min_value, min(m.line.max_value - gap / 2, round(value / 5) * 5))

        def with_limit(value: float) -> DashboardSpec:
            moved = m.model_copy(deep=True)
            moved.line.threshold = value
            return moved

        def with_curve(factor: float) -> DashboardSpec:
            moved = m.model_copy(deep=True)
            moved.line.series[0].values = [
                max(moved.line.min_value, min(moved.line.max_value, v * factor))
                for v in moved.line.series[0].values
            ]
            return moved

        # Two ways to cross the comparison: move the limit past the curve, or —
        # when the curve already sits on the axis edge and the limit has nowhere
        # to go — move the curve past the limit. The first candidate that really
        # flips the answer wins; if neither does, the twin stays and G4 rejects it.
        tries = [with_limit(snap(top + gap if cur == "above" else top - gap))]
        if top:
            under = (m.line.threshold - gap) / top if cur == "above" else (m.line.threshold + gap) / top
            tries.append(with_curve(under))
        for candidate in tries:
            if answer_for(candidate, task) != cur:
                m = candidate
                break
    elif t == "abstain":
        m.blank_panel = None
    elif t == "bar_above_peak":
        peak = max(m.line.series[0].values)
        for factor in (1.25, 0.75, 1.5, 0.5):
            m.line.series[0].values = [
                max(m.line.min_value, min(m.line.max_value, v * factor)) for v in m.line.series[0].values
            ]
            if answer_for(m, task) != task.answer:
                break
    elif t == "series_higher_peak":
        a = max(m.line.series[0].values)
        b = max(m.line.series[1].values)
        m.line.series[1].values = [min(m.line.max_value, v * (a / max(b, 1e-6)) * 1.15) for v in m.line.series[1].values]
    elif t == "gauge_gated_rank":
        g = m.gauge
        g.value = g.warning_max + 8 if g.value < g.warning_max else g.nominal_max / 2
        kind = "boundary"
    elif t == "alarm_gated_lights":
        crit = sum(1 for a in m.alarms if a.severity == "CRIT")
        warn = sum(1 for a in m.alarms if a.severity == "WARN")
        if crit > warn:
            idx = next((i for i, a in enumerate(m.alarms) if a.severity == "CRIT"), None)
            if idx is not None:
                m.alarms[idx].severity = "WARN"  # type: ignore[assignment]
        else:
            idx = next((i for i, a in enumerate(m.alarms) if a.severity == "WARN"), None)
            if idx is not None:
                m.alarms[idx].severity = "CRIT"  # type: ignore[assignment]
        if answer_for(m, task) == task.answer:
            m.lights[0].on = not m.lights[0].on
    twin = task.model_copy(deep=True)
    twin.id = f"{task.id}-t"
    twin.spec_seed = m.seed
    twin.image_key = f"{task.image_key}-t-{task.archetype}"
    twin.pair_id = task.id
    twin.pair_role = "twin"
    twin.frame = task.frame
    twin.answer = answer_for(m, twin)
    return m, twin, kind


def build(
    run_id: str,
    n_specs: int,
    run_seed: int,
    fault_seeds: int = 12,
    out_path: Path | None = None,
    images_root: Path | None = None,
) -> dict[str, Any]:
    img_dir = (images_root or (PUBLIC / "runs")) / run_id
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True, exist_ok=True)
    holdout_dir = (images_root / "holdout") if images_root else (ROOT / "worker" / "holdout")
    if holdout_dir.exists():
        shutil.rmtree(holdout_dir)
    holdout_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[dict[str, Any]] = []
    images: dict[str, tuple[bytes, dict[str, Any]]] = {}
    specs_by_image: dict[str, DashboardSpec] = {}
    gate_fail: Counter[str] = Counter()
    drop_reason: dict[str, str] = {}
    rejects: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    gen_tasks: list[Task] = []
    holdout_tasks: list[dict[str, Any]] = []
    holdout_hashes: dict[str, str] = {}

    for i in range(n_specs):
        seed = run_seed * 1000 + i
        held_out = i % 5 == 4
        spec = generate_spec(seed)
        variant, render_kw, label = scene_variation(seed)
        if label == "axis-shift":
            # The shifted axis is this scene's frame, so the spec carries it
            # before anything is compiled: every answer and tolerance is read
            # off the scale that is actually drawn.
            spec = spec.model_copy(deep=True)
            spec.line.axis = "log" if spec.line.axis == "linear" else "linear"
        split = variant or "in-distribution"
        scene_png, scene_man = render(spec, **render_kw)
        tasks = compile_tasks(spec, seed, slots=plan_scene(seed, variant))
        for t in tasks:
            t.split = split
            t.variant = label

        if held_out:
            # private split: rendered, hashed, never published
            for t in tasks:
                holdout_hashes[t.id] = dhash(scene_png)
            (holdout_dir / f"{seed}.png").write_bytes(scene_png)
            holdout_tasks.extend(
                {
                    "id": t.id,
                    "archetype": t.archetype,
                    "question": t.question,
                    "answer": t.answer,
                    "image": f"{seed}.png",
                    "split": split,
                }
                for t in tasks
            )
            continue

        images[str(seed)] = (scene_png, scene_man)
        specs_by_image[str(seed)] = spec
        gen_tasks.extend(tasks)

        # A twin for about a third of the items: enough couples to measure flip,
        # few enough that the pairs do not double the pack. Twins are the paired
        # panel; they are never counted in the headline accuracy.
        for t in tasks:
            if stable_seed(f"twin:{t.id}") % 100 >= TWIN_PERCENT:
                continue
            try:
                twin_spec, twin_task, edit_kind = twin_for(spec, t, seed + stable_seed(t.id) % 997)
            except (ValueError, StopIteration):
                continue
            twin_png, twin_man = render(twin_spec, **render_kw)
            images[twin_task.image_key] = (twin_png, twin_man)
            specs_by_image[twin_task.image_key] = twin_spec
            t.pair_id = t.id
            t.pair_role = "base"
            twin_task.split = split
            twin_task.variant = label
            pairs.append({"base": t.id, "twin": twin_task.id, "archetype": t.archetype, "edit": edit_kind})
            gen_tasks.append(twin_task)

        # One abstention unit per dashboard: a condition that withdraws evidence,
        # plus the restored twin that proves the item was answerable.
        base_spec, ab, twin_spec, ct = abstain_unit(spec, seed, ABSTAIN_CONDITIONS[i % len(ABSTAIN_CONDITIONS)])
        ab.split = split
        ab.variant = label
        ct.split = split
        ct.variant = label
        ab.pair_id = ab.id
        ab.pair_role = "base"
        ct.pair_id = ab.id
        ct.pair_role = "twin"
        images[ab.image_key] = render(base_spec, **render_kw)
        specs_by_image[ab.image_key] = base_spec
        gen_tasks.append(ab)
        # The restored twin is the scene's own dashboard for three conditions;
        # only the contradictory badge needs its own render, where it agrees.
        images[ct.image_key] = images[str(seed)] if twin_spec == spec else render(twin_spec, **render_kw)
        specs_by_image[ct.image_key] = twin_spec
        gen_tasks.append(ct)
        pairs.append(
            {
                "base": ab.id,
                "twin": ct.id,
                "archetype": "abstain",
                "edit": f"evidence-restored:{ab.ref['condition']}",
            }
        )

    # gate every candidate
    for task in gen_tasks:
        png, manifest = images[task.image_key]
        oracle: str | None = None
        err: str | None = None
        try:
            oracle = oracle_answer(png, manifest, task)
        except OracleError as exc:
            err = str(exc)
        pruned = None
        if task.program is not None:
            try:
                pruned = ir.prune_answers(task.program, specs_by_image.get(task.image_key) or generate_spec(task.spec_seed))
            except Exception:  # noqa: BLE001
                pruned = None
        results, prov = evaluate(manifest, task, oracle, err, pruned)

        # Tier-A audit: a calibration-light re-derivation, run on a sample.
        # It is reported, never used to admit: coverage is partial by design.
        tier_a: str = "not-sampled"
        if task.image_key.endswith(("-t", "-d", "-l", "-a")) is False and int(task.spec_seed) % 4 == 0:
            if tier_a_covered(task.archetype):
                try:
                    ta = oracle_answer_tier_a(png, manifest, task)
                    tier_a = "agree" if ta == task.answer else "differs"
                    prov["tier_a"] = ta
                except OracleError as exc:
                    tier_a = "unreadable"
                    prov["tier_a"] = str(exc)[:80]
            else:
                tier_a = "not-covered"

        texts = [e for e in manifest["elements"] if e["kind"] == "text"]
        rec = {
            "id": task.id,
            "archetype": task.archetype,
            "capability": task.capability,
            "depth": task.depth,
            "split": task.split,
            "scene_id": str(task.spec_seed),
            "variant": task.variant,
            "hops": task.hops,
            "program": ir.render_program(task.program) if task.program is not None else None,
            "question": task.question,
            "answer": task.answer,
            "answer_type": task.answer_type,
            "tolerance": task.tolerance,
            "image": f"/runs/{run_id}/{task.image_key}.png",
            "pair_id": task.pair_id,
            "pair_role": task.pair_role,
            "abstain_condition": (
                task.ref.get("condition") if task.archetype == "abstain" else None
            ),
            "provenance": prov,
            "tier_a": tier_a,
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
            drop_reason[task.id] = fail.gate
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
                drop_reason[p["base"]] = drop_reason[p["twin"]] = "G4"
                rejects.append(
                    {
                        "task_id": p["base"],
                        "archetype": p["archetype"],
                        "gate": "G4",
                        "detail": "twin did not change the answer",
                    }
                )

    # scene independence: two specs whose clean renders are near-identical are one
    # scene counted twice, and a model that memorised one passes both. Twins
    # inside a scene are by design; a cross-scene match fails discrimination,
    # so the later scene leaves whole rather than costing one item of two.
    scene_of: dict[str, int] = {t.image_key: int(t.spec_seed) for t, _r in candidates}
    # Identity is the clean base render of a scene. Twins, OOD clones, degraded
    # copies and abstention bases are derived renders, and a derived render can
    # resemble an unrelated dashboard without that dashboard repeating anything:
    # judging identity by them cost run-08 44 of its 61 scene removals.
    identity_keys = _scene_identity_keys(candidates, drop)
    live_idx = {
        k: dhash(images[k][0], size=SCENE_HASH_SIZE)
        for k in sorted(identity_keys)
        if k in images
    }
    doomed_scenes: set[int] = set()
    cross_removed: list[dict[str, Any]] = []
    for d in near_duplicates(live_idx, threshold=SCENE_MAX_DISTANCE):
        sa, sb = scene_of.get(d["a"]), scene_of.get(d["b"])
        if sa is None or sb is None or sa == sb:
            continue
        later, earlier = max(sa, sb), min(sa, sb)
        if later in doomed_scenes:
            continue
        doomed_scenes.add(later)
        cross_removed.append(
            {
                "scene": str(later),
                "duplicate_of": str(earlier),
                "distance": d["distance"],
                "images": [d["a"], d["b"]],
            }
        )
    for t, _rec in candidates:
        if t.id in drop or int(t.spec_seed) not in doomed_scenes:
            continue
        drop.add(t.id)
        drop_reason[t.id] = "G4"
        rejects.append(
            {
                "task_id": t.id,
                "archetype": t.archetype,
                "gate": "G4",
                "detail": "scene renders the same image as another scene "
                f"(dhash {SCENE_HASH_SIZE}x{SCENE_HASH_SIZE} <= {SCENE_MAX_DISTANCE})",
            }
        )

    kept_tasks = [t for t, rec in candidates if t.id not in drop]
    kept_recs = {rec["id"]: rec for t, rec in candidates if t.id not in drop}

    # answer balance per archetype — twins and OOD clones follow their base
    # rather than being re-sampled, so a pair is either shipped whole or not at all.
    base_tasks = [t for t in kept_tasks if t.pair_role not in ("twin", "ood_clone")]
    followers = [t for t in kept_tasks if t.pair_role in ("twin", "ood_clone")]
    balanced, balance_rejects = balance(base_tasks)
    for br in balance_rejects:
        drop_reason[br["task_id"]] = "G5"
        rejects.append(
            {"task_id": br["task_id"], "archetype": br["archetype"], "gate": "G5", "detail": br["detail"]}
        )
    kept_ids = {t.id for t in balanced}
    kept_ids |= {t.id for t in followers if t.pair_id in kept_ids}
    # Twins and clones can push a shipped archetype past the cap that was applied
    # to its bases, so re-check the assembled set and drop whole pairs to fix it.
    kept_ids, shipped_rejects = balance_shipped([t for t in kept_tasks if t.id in kept_ids])
    for br in shipped_rejects:
        drop_reason[br["task_id"]] = "G5"
        rejects.append(
            {"task_id": br["task_id"], "archetype": br["archetype"], "gate": "G5", "detail": br["detail"]}
        )
    # a follower whose base was dropped leaves with it: attribute it to the same
    # gate so the per-gate reject counts add up to the number of dropped tasks.
    for t in kept_tasks:
        if t.id not in kept_ids and t.id not in drop_reason:
            drop_reason[t.id] = drop_reason.get(t.pair_id or "", "G5")
    balanced = [t for t in kept_tasks if t.id in kept_ids]
    for tid in kept_recs:
        if tid not in kept_ids:
            kept_recs[tid]["status"] = "rejected"

    tasks_out = [kept_recs[t.id] for t in balanced]
    tasks_out.sort(key=lambda r: (r["archetype"], r.get("split", ""), r["id"]))

    # pairing is a claim about the shipped set: only a task whose partner also
    # shipped may say so. A base whose twin was rejected, or a twin whose base
    # was, is published as an unpaired item instead of a broken half-pair.
    surviving_pairs = [p for p in pairs if p["base"] in kept_ids and p["twin"] in kept_ids]
    paired_bases = {p["base"] for p in surviving_pairs}
    for rec in tasks_out:
        if rec["pair_role"] == "base" and rec["id"] not in paired_bases:
            rec["pair_id"] = rec["pair_role"] = None
        elif rec["pair_role"] == "twin" and rec["pair_id"] not in kept_ids:
            rec["pair_id"] = rec["pair_role"] = None

    for key, (png, _m) in images.items():
        if any(r["image"].endswith(f"/{key}.png") for r in tasks_out):
            (img_dir / f"{key}.png").write_bytes(png)

    # fault injection on a sample of specs
    fault = run_fault_injection([run_seed * 1000 + i for i in range(fault_seeds)])

    by_arch = Counter(t["archetype"] for t in tasks_out)
    by_depth = Counter(f"{t['depth']}-hop" for t in tasks_out)
    by_split = Counter(t.get("split", "in-distribution") for t in tasks_out)
    caps = Counter(t["capability"] for t in tasks_out)

    total = len(gen_tasks)
    admitted = len(tasks_out)

    # duplicate report across the published set, at the hash and threshold the
    # scene gate enforces, so the report and the gate cannot disagree. The
    # holdout's contamination control keeps the stricter 8x8 / <=3 rule: throwing
    # away a private spec is cheap, throwing away a published scene is not.
    published_keys = {k for k in images if any(r["image"].endswith(f"/{k}.png") for r in tasks_out)}
    idx8 = {k: dhash(images[k][0]) for k in published_keys}
    idx = {k: dhash(images[k][0], size=SCENE_HASH_SIZE) for k in published_keys}
    dupes = near_duplicates(idx, threshold=SCENE_MAX_DISTANCE)

    # holdout isolation: an item whose image is within dhash <= 3 of a published
    # image is not a contamination control, so it leaves the private split.
    published_hashes = list(idx8.values())
    holdout_index = {
        k: h for k, h in holdout_hashes.items() if not any(hamming(h, v) <= 3 for v in published_hashes)
    }
    if len(holdout_index) != len(holdout_hashes):
        kept_specs = {t["image"].rsplit(".", 1)[0] for t in holdout_tasks if t["id"] in holdout_index}
        for png in holdout_dir.glob("*.png"):
            if png.stem not in kept_specs:
                png.unlink()
        holdout_tasks = [t for t in holdout_tasks if t["id"] in holdout_index]

    # one ledger for every dropped task: the per-gate counts, the total and the
    # published log all come from it, so they reconcile by construction.
    gate_fail = Counter(drop_reason.values())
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
        "schema_version": SCHEMA_VERSION,
        "run": {
            "id": run_id,
            "label": run_id.upper().replace("-", " "),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seed": run_seed,
            "pack": pack_identity(run_seed, n_specs),
            "specs": n_specs,
            "candidates": total,
            "images": len(published_keys),
            "images_rendered": len(images),
            "admitted": admitted,
            "yield": round(admitted / total, 3) if total else 0.0,
            "oracle_agreement": round(
                sum(1 for t in tasks_out if t["provenance"]["agrees"]) / admitted, 3
            )
            if admitted
            else 0.0,
            "pairs": len(surviving_pairs),
            "abstain_items": by_arch.get("abstain", 0),
            "fault": fault,
            "tier_a": _tier_a_summary(tasks_out),
            "duplicates": _duplicate_summary(
                dupes, surviving_pairs, tasks_out, scene_of, cross_removed
            ),
            "scenes": _scene_summary(tasks_out),
            "holdout": {
                "n_specs": n_specs // 5,
                "n_items": len(holdout_tasks),
                "excluded_near_duplicate": len(holdout_hashes) - len(holdout_index),
                "location": "worker/holdout (not published)",
                "overlap": len(
                    [1 for h in holdout_index.values() if any(hamming(h, v) <= 3 for v in idx8.values())]
                ),
                "max_hamming": 3,
            },
            "splits": dict(by_split),
            "mix": {
                "declared": {kind: share / 100 for kind, share in VARIANT_MIX},
                "variant_target": VARIANT_ITEM_TARGET,
                "slots": {archetype: share / 100 for archetype, share in SCENE_SLOTS},
            },
            "eval": None,
            "baseline": None,
            "image_size": [W, H],
        },
        "gates": gates,
        "rejects": _reject_summary(rejects),
        "facets": {
            "archetypes": [{"name": k, "n": v} for k, v in by_arch.most_common()],
            "depths": [{"name": k, "n": v} for k, v in sorted(by_depth.items())],
            "capabilities": [{"name": k, "n": v} for k, v in caps.most_common()],
            "splits": [{"name": k, "n": v} for k, v in by_split.most_common()],
        },
        "tasks": tasks_out,
        "pairs": surviving_pairs,
        "rejected": _reject_sample(rejects),
    }
    bundle["run"]["rejected_total"] = len(drop_reason)
    bundle["run"]["rejected_published"] = len(bundle["rejected"])
    (holdout_dir / "index.json").write_text(
        json.dumps({"items": holdout_tasks, "hashes": holdout_index}, indent=1)
    )
    try:
        audit_dir = (out_path.parent / "audit") if out_path else (PUBLIC / "data" / "audit")
        bundle["run"]["audit"] = audit_sheet(
            bundle, audit_dir, key_dir=ROOT / "data" / "audit"
        )
    except (KeyError, ValueError):
        bundle["run"]["audit"] = None
    write_bundle(bundle, out_path)
    return bundle


def _gate_detail(gid: str) -> str:
    return {
        "G1": "All labels >=10px, within panel, contrast >=3.0 (primary >=4.5)",
        "G2": "Every hop's evidence present, unclipped, and the oracle can read it",
        "G3": "Constructed answer equals pixel-derived answer within tolerance",
        "G4": "Minimal-edit twin flips the answer; no scene repeats another scene's pixels",
        "G5": "No single answer exceeds max(2 items, 45% of its archetype)",
        "G6": "Text-only accuracy must stay near chance",
        "G7": "No pruned program (drop a clause / force the other branch) reproduces the answer",
    }.get(gid, "")


def _reject_sample(rejects: list[dict[str, Any]], per_gate: int = 12) -> list[dict[str, Any]]:
    """A published log that keeps every gate visible.

    A flat cut put G5 rows past the end, so the board showed no G5 reason at all.
    Round-robin across gates keeps the first rows representative of every gate,
    then a per-gate cap bounds the total.
    """
    by_gate: dict[str, list[dict[str, Any]]] = {}
    for r in rejects:
        by_gate.setdefault(r["gate"], []).append(r)
    queues = {gid: by_gate[gid][:per_gate] for gid in sorted(by_gate)}
    out: list[dict[str, Any]] = []
    while any(queues.values()):
        for gid in sorted(queues):
            if queues[gid]:
                r = queues[gid].pop(0)
                out.append(
                    {
                        "task_id": r["task_id"],
                        "archetype": r["archetype"],
                        "gate": r["gate"],
                        "detail": r["detail"],
                    }
                )
    return out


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


def _tier_a_summary(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Tier-A agreement measured on the shipped set, with its coverage ratio."""
    counts = Counter(t["tier_a"] for t in tasks)
    agree = counts.get("agree", 0)
    differs = counts.get("differs", 0)
    compared = agree + differs
    return {
        "agree": agree,
        "differs": differs,
        "unreadable": counts.get("unreadable", 0),
        "not_covered": counts.get("not-covered", 0),
        "not_sampled": counts.get("not-sampled", 0),
        "compared": compared,
        "admitted": len(tasks),
        "coverage": round(compared / len(tasks), 3) if tasks else 0.0,
        "scope": "shipped tasks; sample of specs whose seed % 4 == 0; panel hint + axis frame only",
    }


def _scene_identity_keys(candidates: list[tuple[Any, Any]], drop: set[str]) -> set[str]:
    """Image keys that speak for a scene: a clean scene's own render, nothing else.

    A twin, a restored abstention twin and every variant render (degraded,
    annotation-off, layout or axis shifted) are derived views of a scene. They
    can resemble an unrelated dashboard without that dashboard being a repeat of
    anything, so they never stand in for one.
    """
    return {
        t.image_key
        for t, _rec in candidates
        if t.id not in drop
        and t.pair_role in ("base", None)
        and t.variant == "clean"
        and not t.archetype.startswith("abstain")
    }


def _duplicate_summary(
    dupes: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    scene_of: dict[str, int],
    cross_removed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Near-duplicate report that states what the sample is and what it means.

    ``dupes`` keys are image stems; ``pairs`` holds task ids. Map pairs through
    each task's published image so the two namespaces can be compared. A match
    inside one scene is the sibling twin the pack built on purpose; a match
    across scenes is redundancy, and the build drops the later scene for it.
    A match that touches a derived render (twin, OOD clone, abstention base) is
    a variant of a scene, never a second scene, and is counted separately.
    """
    stem = {t["id"]: Path(t["image"]).stem for t in tasks}
    pair_keys = {
        frozenset((stem[p["base"]], stem[p["twin"]]))
        for p in pairs
        if p["base"] in stem and p["twin"] in stem
    }
    confirmed = [d for d in dupes if frozenset((d["a"], d["b"])) in pair_keys]
    sibling = [
        d for d in dupes if scene_of.get(d["a"]) == scene_of.get(d["b"]) and d not in confirmed
    ]
    cross = [d for d in dupes if scene_of.get(d["a"]) != scene_of.get(d["b"])]
    variants = {
        stem[t["id"]]
        for t in tasks
        if t.get("pair_role") in ("twin", "ood_clone")
        or (t.get("variant") or "clean") != "clean"
        or t.get("abstain_condition")
    }
    cross_variant = [d for d in cross if d["a"] in variants or d["b"] in variants]
    cross = [d for d in cross if d not in cross_variant]
    return {
        "n": len(dupes),
        "threshold": SCENE_MAX_DISTANCE,
        "hash": f"dhash {SCENE_HASH_SIZE}x{SCENE_HASH_SIZE}",
        "identity": "base clean renders only; twins, OOD clones and abstention "
        "bases are variants of a scene and never stand in for one",
        "published_pairs": len(confirmed),
        "sibling_pairs": len(sibling),
        "cross_scene_pairs": len(cross),
        "cross_scene_variant_pairs": len(cross_variant),
        "cross_scene_removed": cross_removed,
        "not_published_pairs": len(dupes) - len(confirmed),
        "sample": dupes[:10],
        "sample_of": f"first {min(10, len(dupes))} of {len(dupes)}",
        "enforced": True,
        "note": "Sibling twins inside one scene are by design. A cross-scene match "
        "between two clean renders fails G4 discrimination and the later scene is "
        "dropped whole, so every published scene has pixels no other scene repeats. "
        "Abstention bases are degraded copies of their own scene and are judged "
        "through it; where one resembles another scene's render, the pair is "
        "counted under cross_scene_variant_pairs, not as a repeated scene.",
    }


def _scene_summary(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Items per scene: the independent unit behind every clustered interval."""
    per: Counter[str] = Counter(t["scene_id"] for t in tasks)
    sizes = sorted(per.values())
    if not sizes:
        return {"n": 0, "items": 0, "per_scene": {"min": 0, "p50": 0, "p90": 0, "max": 0, "mean": 0.0}}
    p50 = sizes[len(sizes) // 2]
    p90 = sizes[min(len(sizes) - 1, int(0.9 * len(sizes)))]
    return {
        "n": len(per),
        "items": len(tasks),
        "per_scene": {
            "min": sizes[0],
            "p50": p50,
            "p90": p90,
            "max": sizes[-1],
            "mean": round(len(tasks) / len(per), 2),
        },
        "histogram": [
            {"items": n, "scenes": c} for n, c in sorted(Counter(sizes).items())
        ],
        "note": "Items inside one scene share pixels. Every accuracy in the report "
        "resamples scenes, not items, so this is the effective sample size.",
    }


def write_bundle(bundle: dict[str, Any], path: Path | None = None) -> Path:
    path = path or (PUBLIC / "data" / "run.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bundle, indent=1))
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description="METER task factory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--run-id", default="run-08")
    b.add_argument("--specs", type=int, default=480)
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--fault-seeds", type=int, default=12)
    b.add_argument("--out", type=Path, default=None, help="bundle path (default public/data/run.json)")
    b.add_argument("--images-dir", type=Path, default=None, help="image root (default public/runs)")
    g = sub.add_parser("audit-grade", help="score a completed human audit sheet against the hidden key")
    g.add_argument("--sheet", type=Path, default=PUBLIC / "data" / "audit" / "audit-sheet.csv")
    g.add_argument("--key", type=Path, default=ROOT / "data" / "audit" / "audit-key.json")
    g.add_argument("--out", type=Path, default=PUBLIC / "data" / "audit" / "audit-grade.json")
    g.add_argument("--bundle", type=Path, default=PUBLIC / "data" / "run.json")
    args = ap.parse_args()
    if args.cmd == "audit-grade":
        grade = audit_ceiling(args.sheet, args.key)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(grade, indent=1))
        if args.bundle.exists():
            bundle = json.loads(args.bundle.read_text())
            audit = bundle.setdefault("run", {}).setdefault("audit", {}) or {}
            audit["grade"] = grade
            bundle["run"]["audit"] = audit
            write_bundle(bundle, args.bundle)
        print(
            f"audit: {grade['n_items']} items, agreement {grade['agreement']}, "
            f"ceiling {grade['human_ceiling']} "
            f"(judges {grade['per_judge']['judge_answer_1']['accuracy']} / "
            f"{grade['per_judge']['judge_answer_2']['accuracy']}), "
            f"contested {len(grade['contested'])}"
        )
        print(json.dumps({k: grade[k] for k in ("causes", "contested")}, indent=1))
        return
    if args.cmd == "build":
        bundle = build(
            args.run_id,
            args.specs,
            args.seed,
            args.fault_seeds,
            out_path=args.out,
            images_root=args.images_dir,
        )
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
