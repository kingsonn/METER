"""Pack identity and clustered intervals.

These pin the two claims a lab checks first: the pack id names the exact
generator that made the items, and every accuracy interval is built by
resampling scenes rather than items.
"""
from __future__ import annotations

import json
from pathlib import Path

from worker.cli import _duplicate_summary
from worker.eval.run import wilson
from worker.eval.stats import cluster_bootstrap
from worker.pack import pack_identity

ROOT = Path(__file__).resolve().parents[1]
RUN = json.loads((ROOT / "public" / "data" / "run.json").read_text())


def test_pack_id_is_deterministic() -> None:
    assert pack_identity(8, 240)["id"] == pack_identity(8, 240)["id"]


def test_pack_id_changes_with_seed_and_spec_count() -> None:
    assert pack_identity(8, 240)["id"] != pack_identity(9, 240)["id"]
    assert pack_identity(8, 240)["id"] != pack_identity(8, 480)["id"]


def test_shipped_bundle_matches_the_current_generator() -> None:
    """A generator edit without a rebuild is a lying pack id, so fail loudly."""
    run = RUN["run"]
    assert run["pack"]["id"] == pack_identity(run["seed"], run["specs"])["id"], (
        "public/data/run.json was built from other sources; rebuild the bundle"
    )
    assert run["pack"]["specs"] == run["specs"]


def test_every_published_task_carries_a_scene() -> None:
    assert all(t.get("scene_id") for t in RUN["tasks"])
    assert RUN["run"]["scenes"]["n"] < len(RUN["tasks"])


def test_scene_summary_agrees_with_tasks() -> None:
    scenes = {t["scene_id"] for t in RUN["tasks"]}
    summary = RUN["run"]["scenes"]
    assert summary["n"] == len(scenes)
    assert summary["items"] == len(RUN["tasks"])
    assert sum(h["scenes"] for h in summary["histogram"]) == len(scenes)
    assert sum(h["items"] * h["scenes"] for h in summary["histogram"]) == len(RUN["tasks"])


def test_cluster_bootstrap_perfect_is_pinned() -> None:
    assert cluster_bootstrap([("a", 1.0), ("b", 1.0), ("b", 1.0)]) == (1.0, 1.0, 2)


def test_cluster_bootstrap_brackets_the_point_and_is_deterministic() -> None:
    rows = [(str(i % 7), 1.0 if i % 3 else 0.0) for i in range(70)]
    lo, hi, k = cluster_bootstrap(rows)
    point = sum(v for _, v in rows) / len(rows)
    assert k == 7
    assert 0.0 <= lo <= point <= hi <= 1.0
    assert (lo, hi, k) == cluster_bootstrap(rows)


def test_cluster_bootstrap_empty() -> None:
    assert cluster_bootstrap([]) == (0.0, 0.0, 0)


def test_clustered_interval_is_wider_than_item_interval() -> None:
    """One bad scene of ten must cost more than one bad item of two hundred."""
    rows = [("bad", 0.0)] * 20 + [(f"ok{i}", 1.0) for i in range(9) for _ in range(20)]
    lo, hi, k = cluster_bootstrap(rows)
    assert k == 10
    w_lo, w_hi = wilson(180, 200)
    assert hi - lo > 2 * (w_hi - w_lo)


def _task(tid: str, stem: str) -> dict:
    return {"id": tid, "image": f"/runs/run-x/{stem}.png"}


def test_duplicate_summary_separates_siblings_from_cross_scene() -> None:
    tasks = [_task("a", "100"), _task("b", "100-t"), _task("c", "200")]
    dupes = [
        {"a": "100", "b": "100-t", "distance": 1},
        {"a": "100", "b": "200", "distance": 2},
    ]
    scene_of = {"100": 100, "100-t": 100, "200": 200}
    summary = _duplicate_summary(dupes, [], tasks, scene_of, [])
    assert summary["sibling_pairs"] == 1
    assert summary["cross_scene_pairs"] == 1
    assert summary["enforced"] is True
