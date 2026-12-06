# Variation

A benchmark that shows a model one clean dashboard per question measures one skill: reading
printed numbers. METER varies the *scene* — the whole picture the model is handed — across
four axes, and asks the same kind of question through each of them. This page explains what
the axes are, how the assignment works, and what the numbers mean.

## The rule: a variant is the scene's render

There is no clean copy beside a degraded one. When a scene carries a variation, that
variation *is* the image the model sees, so:

- the share of variant scenes is the share of variant items;
- one dashboard costs one image, not two;
- "scene" keeps meaning "one picture a model looked at".

The design this replaced published a clean render and a degraded copy of the same spec,
spent two images on one dashboard, and diluted the variant slice to 13.1% of items against
a 30% target. The pack now measures 32.3% of items on a declared 30% of scenes.

## The four axes

| Axis | Render change | Answer | What it isolates |
|---|---|---|---|
| `field-conditions` | glare / occlusion / downscale to 55% / JPEG round-trip | unchanged | robustness of the read to pixels, with the layout and every label intact |
| `annotation-off` | numeric labels on bars, line points and the needle removed | unchanged, and only ordinal archetypes are asked | geometry and axis reading without printed text |
| `layout-shift` | panels swapped into the mirrored slot | recompiled from the moved spec | finding the right panel before reading it |
| `axis-shift` | axis range or log/linear changed | recompiled on the scale actually drawn | interpreting the axis instead of the bar height |

The answer survives a *render* change because the spec did not change: glare, occlusion,
downscale and JPEG alter pixels, not the world. Layout and axis are spec changes, so the
questions are compiled again from the moved or rescaled spec — the answer is still derived
from the numbers the renderer drew, which is what keeps G3 (constructive vs pixel) honest.

### `annotation-off` is the one that separates perception from OCR

Every other axis leaves the number printed somewhere. With the labels gone, the only route
to the answer is the bar height against the ticks, the point against the axis, or the
needle against the zone bands. That is why this axis only asks archetypes that survive
without numbers — `bar_rank`, `series_higher_peak`, `threshold`, `gauge_zone` — and never
`bar_read`: a panel with no scale cannot answer "what is the value of PUMP-C", and asking it
would produce an unfair item rather than a hard one.

### The field conditions

| Kind | What changes | Why it is in the pack |
|---|---|---|
| glare | a bright gradient wash over a panel corner | screens in a lit room, and photos of screens |
| occlude | a rectangle over part of a panel | a dialog, a hand, a reflection; the occluded evidence is either still readable or the item is rejected |
| downscale | the panel re-rendered at 55% and placed back | low-resolution screenshots and thumbnails |
| jpeg | a low-quality JPEG round-trip | artefacts on thin lines and small glyphs |

Occlusion is not a random blur: G2 checks that the evidence an occluder hides is either
still visible or the item is rejected, so an occluded scene asks a question the remaining
pixels can answer.

## How a scene lands in a cell

`worker/mix.py` holds two declared tables:

- `VARIANT_MIX` — shares of 100 published scenes: field-conditions 13, annotation-off 10,
  layout-shift 8, axis-shift 4, so 35 of 100 scenes carry a variation;
- `SCENE_SLOTS` — shares of 100 scenes per archetype, with the two easiest reads capped so
  they cannot become half the pack.

The assignment is a **stratified walk**, not a hash: each decision walks its own
permutation of 0–99 over `seed % 1000` with a step coprime with 100. Every 100 specs
therefore visit the whole table, and each axis lands within a few scenes of its declared
share on every build. Two decisions get different shuffles, so a scene that lands in one
band does not land in the other — the linear walk this replaced made every
`annotation-off` scene a hit for `light_count`.

Under the declared table, a variant scene is drawn *above* the item target on purpose: a
variant scene asks fewer questions than a clean one and its renders are rejected more often.
Measured yield per published scene is 6.9 items clean, 6.3 field-conditions, 6.6
axis-shift, and 4.2 for layout-shift and annotation-off, so 35 variant scenes in 100 hold
the shipped item share near 30%.

## The shipped distribution

Declared shares are shares of the mix table; scenes and items are counted from the bundle.

<!-- generated:mix -->

| Axis | Declared share of scenes | Scenes | Items | Share of items |
|---|---|---|---|---|
| in-distribution | 65.0% (remainder) | 249 | 1,693 | 67.7% |
| field-conditions | 13.0% | 50 | 311 | 12.4% |
| annotation-off | 10.0% | 40 | 179 | 7.2% |
| layout-shift | 8.0% | 31 | 218 | 8.7% |
| axis-shift | 4.0% | 14 | 101 | 4.0% |
| **variant total** | 30.0% | 135 | 809 | 32.3% |

<!-- end:mix -->

Per-archetype counts and the split view of the measurement are in
[../reference/numbers.md](../reference/numbers.md).

## Why the mix is declared, not sampled

A hash mod 100 over one build put the variant share at 23.5% against a table that said 30,
and spread per-archetype counts from 74 to 208 against a declared 104. A table plus a
stratified walk puts every axis within a few items of its share on every build, and
`tests/test_pack_mix.py` pins both the declared table and the shipped share band, so a
change in either is a deliberate change with a failing test to argue with.

## What variation this pack does not have

- No photographic realism: every dashboard is drawn by Pillow, so there is no camera noise,
  no perspective, no screen moiré.
- No motion or video frames: one scene is one still.
- No adversarial patches or text overlays designed to fool a specific model.
- No cross-language or RTL panels.

These are honest gaps, not oversights: adding one means adding a gate that can still prove
the answer, and a variation axis without a proof is a source of label noise.
