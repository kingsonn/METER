# Decisions

## Pairing metadata describes the shipped bundle, not the generator
`pair_role` is published only for tasks whose partner also survived admission. `worker/cli.py`
marks abstention bases as bases, reconciles every record against the surviving pair list, and
derives `run.pairs` from that list. Reason: the explorer claimed "unpaired" for 27 abstention items
that had twins and "paired" for 23 composite bases whose twin was rejected.

## Eval shipping gate
A run ships only if image accuracy ≥ 0.70 and the text-only baseline ≤ 0.20
(`worker/eval/run.py`, `shipping_gate`, exit 1 when blocked, recorded at
`run.eval.shipping_gate`). Calibrated on run-07 gemma (0.774 / 0.028); change the constants only
with a run that justifies the new floor. The measured run-08 rebuild sits at 0.626 (72/115) with
6/10 line_peak items unparsed: that is headroom, not a reason to move the bar. Tests separate
validity (the recorded accuracy recomputes from the answers) from the floor (a unit test pins
0.70 / 0.20 and the boundary), so a blocked bundle can stay green without the floor moving.
Twins are excluded from the headline and from every per-archetype and per-split rate: a couple is
measured by its flip rate, and counting both halves made accuracy depend on twin sampling.
An evaluation with no model results is blocked, not passed: `validity_gate` returns a reason for
an empty result list, so a pack nobody has read cannot report "may ship" (it used to return no
reasons at all). `tests/test_bundle_invariants.py:test_a_pack_with_no_evaluation_is_blocked_not_shipped`
pins it; the three tests that read recorded eval numbers skip until step 7 fills `run.eval`.

## Pack id names the generator, so edit-then-no-rebuild fails the suite
`run.pack.id` (`worker/pack.py`) hashes the generator sources, seed, spec count and gate
constants. `tests/test_pack_and_stats.py` asserts the shipped `public/data/run.json` still matches
the current sources, so any edit under `worker/world|tasks|render|gates|verify|mix.py` requires a
rebuild before the tests pass. That is deliberate: a score must be traceable to the code that made
the pixels. `worker/cli.py` decides which specs ship and is not in that list — adding it changes
the id, so it lands with the next rebuild.

## A variant is the scene's render, not a second image beside a clean one
`worker/mix.py:scene_variation` returns the render kwargs (or the axis flip, applied to the spec
before anything is compiled) and `worker/cli.py` publishes one image per scene. Reason: the paired
design (clean render plus a degraded copy of the same spec) spent two images on one dashboard and
diluted the variant slice to 13.1% of items against a 30% target. Whole-scene variants make the
share of scenes the share of items (29.7% projected on the run-08 block), keep "scene" meaning one
picture a model looked at, and halve the images a variant dashboard costs.

## The mix is a declared table, assigned by a stratified walk of the run index
`SCENE_SLOTS` and `VARIANT_MIX` in `worker/mix.py` are shares of 100 published scenes, and
`_bucket(seed, label)` walks them with a per-decision step coprime with 100 over `seed % 1000`.
Reason: a hash mod 100 over the run-08 block gave 23.5% variant where the table says 30 and
per-archetype counts from 74 to 208 against a declared 104. A stratified walk puts each archetype
within a few items of its declared share on every build (measured: 136 bar_read, 145 gauge_zone,
136 threshold, 101-142 for the rest, 3.7 items a scene, 39.7% compositional at 480 specs).
The table is currently 0.13 field-conditions / 0.10 annotation-off / 0.08 layout-shift /
0.04 axis-shift (35 scenes of 100): after the swapped-layout fix restored the layout-shift
questions, the 480-spec build admits 2,502 items with 809 variant (32.3%), inside the 27-33%
band `test_the_shipped_bundle_carries_the_declared_mix` enforces.

## A published pair carries both halves, so the twin budget is a share of the pack
`twins / bases` is 1.0 by construction — `pair_role` is published only when the partner survived,
so every pair contributes one base task and one twin task. The shipped-bundle test therefore
asserts `twins == bases == len(run.pairs)` and `0.20 <= twins / items <= 0.45`; an earlier
`twins / bases <= 0.45` could never pass once any pair existed.

## A degraded render is judged at the floor its pixels can meet
G1 uses the clean floor (10px, contrast 3.0/4.5) for every in-distribution item and the declared
degraded floor (6px, 1.8/2.5) when the manifest says `degraded`
(`DEGRADED_*` in `worker/gates/admission.py`, pinned in `gate_version`). The manifest carries the
glyph scale a downscale applies, so the gate measures the shipped pixels rather than the drawn
ones, and the oracle still has to read the degraded item or G2/G3 reject it.

## Scenes, not items, are the unit of evidence
Every accuracy in the eval is interval-estimated by resampling `scene_id` clusters
(`worker/eval/stats.py`), and each row reports the scene count it rests on. Item-level Wilson
intervals were too narrow once it was clear that 1,000+ items sit on ~130-480 dashboards.

## Scene identity is a clean scene's own render at 16x16, not any render at 8x8
Cross-scene near-duplicates still fail G4 and the later scene leaves whole, but identity is judged
on clean scenes only (`_scene_identity_keys` in `worker/cli.py`) and with a 16x16 dhash
(`SCENE_HASH_SIZE`, `SCENE_MAX_DISTANCE = 8`). Reason: at 8x8 the hash separated layout families,
not images — 8003 and 8188 differ in every bar, series and alarm yet sat 2-4 bits apart and 8188
was dropped, while minimal edits ran to 42. At 16x16 a re-render is distance 0 and two distinct
clean renders never came closer than 17 on run-08. Twins, restored abstention twins and every
variant render are derived views of a scene: 44 of the 61 scene removals in the run-08 bundle were
caused by one of them, which is why the rebuild is expected to restore those scenes.

## Docs are plain Markdown with generated numbers, no docs site
`docs/` follows Diataxis (index, explanation, how-to, reference) and is read on GitHub and inside
the tarball, so there is no Docusaurus/MkDocs build or publish step. No number is typed by hand:
`scripts/docs_numbers.py` renders 12 blocks (headline, pack, funnel, gates, mix, archetypes,
measurement, capability, splits, pairs, abstain, verification) into `README.md` and `docs/*.md`
between `<!-- generated:NAME -->` markers, and `scripts/docs_reference.py` renders
`docs/reference/cli.md` from each `--help`. `tests/test_docs_links.py` fails on a stale block, a
stale CLI page, a broken relative link, or a docs page missing from the index; `.github/workflows/
checks.yml` runs both `--check` scripts as their own step. Reason: the counts a lab trusts most
move on every rebuild, and a stale table reads exactly like a wrong one.
