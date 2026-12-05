"""Intervals that respect the scene structure of the pack.

Items rendered from one dashboard are not independent draws: a scene that the
model reads badly costs it every item on that scene. Resampling items therefore
reports an interval that is too narrow, so every accuracy in the report is
interval-estimated by resampling *scenes* with replacement.
"""
from __future__ import annotations

import random
from typing import Iterable, Sequence

REPS = 2000
SEED = 1986
METHOD = "cluster bootstrap over scenes (2000 resamples)"


def cluster_bootstrap(
    rows: Iterable[tuple[str | int | None, float]],
    reps: int = REPS,
    seed: int = SEED,
    alpha: float = 0.05,
) -> tuple[float, float, int]:
    """Percentile interval for the item-weighted mean, resampling scenes.

    ``rows`` is ``(scene_id, value)`` in [0, 1]. Items without a scene id fall
    into one shared cluster, which keeps the interval honest for old bundles
    that carry no scene field.
    """
    clusters: dict[str, list[float]] = {}
    total = 0.0
    n = 0
    for scene, value in rows:
        clusters.setdefault("unknown" if scene is None else str(scene), []).append(float(value))
        total += float(value)
        n += 1
    if n == 0:
        return 0.0, 0.0, 0
    point = total / n
    groups = list(clusters.values())
    k = len(groups)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(reps):
        hits = 0.0
        seen = 0
        for _ in range(k):
            group = groups[rng.randrange(k)]
            hits += sum(group)
            seen += len(group)
        means.append(hits / seen)
    means.sort()
    lo = means[int((alpha / 2) * reps)]
    hi = means[min(reps - 1, int((1 - alpha / 2) * reps))]
    return round(max(0.0, min(lo, point)), 3), round(min(1.0, max(hi, point)), 3), k


def interval(
    pairs: Sequence[tuple[str | int | None, bool]],
) -> tuple[float, float, int]:
    return cluster_bootstrap((scene, 1.0 if ok else 0.0) for scene, ok in pairs)
