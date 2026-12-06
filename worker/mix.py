"""The declared pack mix: what a scene asks, and which variation it carries.

A scene is one dashboard image. When a scene carries a variation — degraded,
annotation-off, layout-shifted or axis-shifted — that variation *is* the scene's
render: the pack does not publish a clean copy of the same dashboard beside it.
So the share of scenes is the share of items, one dashboard costs one image, and
"scene" keeps meaning "one picture a model looked at".

Every draw is a hash of the seed. Nothing here reads a scene index or an order,
so the same spec always lands in the same cell of the same table.
"""
from __future__ import annotations

import hashlib
import random
from functools import lru_cache
from collections.abc import Sequence

# Shares of 100 published scenes. Everything not listed stays clean.
# The degraded family (field-conditions + annotation-off) is 23, layout 8 and
# axis 4. The scenes are drawn above the item target because a variant scene
# asks fewer questions than a clean one and the gates reject more of its
# renders: measured yields per published scene are 6.9 items clean, 6.3
# field-conditions, 6.6 axis-shift and 4.2 for layout-shift and annotation-off,
# so 35 variant scenes in 100 hold the shipped item share near 29 of 100.
# tests/test_pack_mix.py pins both the declared table and the shipped share.
VARIANT_MIX: tuple[tuple[str, int], ...] = (
    ("field-conditions", 13),
    ("annotation-off", 10),
    ("layout-shift", 8),
    ("axis-shift", 4),
)
VARIANT_SCENE_SHARE = sum(share for _kind, share in VARIANT_MIX)
VARIANT_ITEM_TARGET = 0.30

# How a degraded scene is degraded. Occlusion is in the rotation because a
# control-room screenshot with something over it is a condition labs meet; the
# gates reject the items whose evidence the occluder actually hides.
DEGRADE_KINDS = ("downscale", "jpeg", "glare", "occlude")

# Only ordinal questions survive a dashboard with no numbers on it: a panel with
# no scale cannot answer "what is the value of PUMP-C".
ANNOTATION_OFF_ARCHETYPES = frozenset({"bar_rank", "series_higher_peak", "threshold", "gauge_zone"})

COMPOSITIONAL = frozenset(
    {"bar_above_peak", "series_higher_peak", "gauge_gated_rank", "alarm_gated_lights"}
)

# What a scene asks, in shares of 100 published scenes, drawn independently per
# archetype. The two easiest reads are capped so they cannot become half the
# pack, the seven single-panel archetypes stay above the plan's 100-item floor,
# and the four compositional items carry ~40% of the items. bar_above_peak is
# drawn high on purpose: G7 pruning drops it whenever the count follows from a
# shortcut, so a third of the draws never become items.
SCENE_SLOTS: tuple[tuple[str, int], ...] = (
    ("bar_read", 36),
    ("gauge_zone", 36),
    ("threshold", 35),
    ("bar_rank", 27),
    ("line_peak", 27),
    ("light_count", 33),
    ("alarm_count", 33),
    ("bar_above_peak", 55),
    ("series_higher_peak", 36),
    ("gauge_gated_rank", 34),
    ("alarm_gated_lights", 34),
)

SINGLE_PANEL = frozenset(a for a, _share in SCENE_SLOTS if a not in COMPOSITIONAL)


@lru_cache(maxsize=None)
def _perm(label: str) -> tuple[int, ...]:
    """A label-specific permutation of 0-99, built once per label.

    Every 100 published specs walk the whole permutation, so each decision gets
    its declared share instead of a hash's neighbourhood of it. Two decisions
    get different shuffles, so a scene that lands in one band does not land in
    the other: the linear walk this replaces made every annotation-off scene a
    hit for light_count.
    """
    order = list(range(100))
    random.Random(label).shuffle(order)
    return tuple(order)


def _published_rank(seed: int) -> int:
    """How many published specs come before this one in its run.

    Every fifth spec is held out. Walking the raw index skips one bucket in
    five, so the rank of the published specs is what the walk counts.
    """
    index = seed % 1000
    return index - (index + 1) // 5


def _bucket(seed: int, label: str) -> int:
    """Where one spec falls for one decision: stratified, deterministic, order-free."""
    return _perm(label)[_published_rank(seed) % 100]


def variant_for(seed: int) -> str | None:
    """Which deliberate variation a scene gets, from its seed (never from order)."""
    bucket = _bucket(seed, "variant")
    upto = 0
    for kind, share in VARIANT_MIX:
        upto += share
        if bucket < upto:
            return kind
    return None


def degrade_for(seed: int) -> str:
    """Which field condition a degraded scene is rendered under."""
    return DEGRADE_KINDS[_bucket(seed, "degrade") % len(DEGRADE_KINDS)]


def scene_variation(seed: int) -> tuple[str | None, dict[str, object], str]:
    """The variation a scene carries: (split kind, render kwargs, variant label).

    ``axis-shift`` returns no render keyword because it is not a drawing option:
    the spec's axis is flipped before anything is compiled, so every answer and
    tolerance is read off the scale that is actually drawn.
    """
    kind = variant_for(seed)
    if kind == "field-conditions":
        degrade = degrade_for(seed)
        return kind, {"degrade_kind": degrade}, degrade
    if kind == "annotation-off":
        return kind, {"annotate": False}, "annotation-off"
    if kind == "layout-shift":
        return kind, {"layout": "swapped"}, "layout-shift"
    if kind == "axis-shift":
        return kind, {}, "axis-shift"
    return None, {}, "clean"


def pick_one(seed: int, label: str, options: Sequence[str]) -> str:
    """One of `options`, chosen by the seed: for a scene that can carry only one.

    Order must never decide: the old chart block was an ``elif`` chain, so
    bar_rank took every scene that planned a threshold as well, and threshold
    never reached its declared share.
    """
    return min(options, key=lambda o: (_bucket(seed, f"{label}:{o}"), o))


def _first(seed: int, pool: frozenset[str], allowed: frozenset[str] | None) -> str:
    candidates = sorted(a for a in pool if allowed is None or a in allowed)
    return min(candidates, key=lambda a: (_bucket(seed, f"floor:{a}"), a))


def plan_scene(seed: int, variant: str | None = None) -> tuple[str, ...]:
    """Which archetypes this scene asks, drawn from the declared shares.

    Each archetype is drawn on its own, then a floor of one compositional and
    one single-panel item keeps a scene from spending its render on nothing. An
    annotation-off scene is drawn from the ordinal archetypes only.
    """
    allowed = ANNOTATION_OFF_ARCHETYPES if variant == "annotation-off" else None
    slots = [
        archetype
        for archetype, share in SCENE_SLOTS
        if _bucket(seed, f"slot:{archetype}") < share and (allowed is None or archetype in allowed)
    ]
    if not any(a in COMPOSITIONAL for a in slots):
        slots.append(_first(seed, COMPOSITIONAL, allowed))
    if not any(a in SINGLE_PANEL for a in slots):
        slots.append(_first(seed, SINGLE_PANEL, allowed))
    return tuple(slots)
