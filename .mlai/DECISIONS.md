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

## Pack id names the generator, so edit-then-no-rebuild fails the suite
`run.pack.id` (`worker/pack.py`) hashes the generator sources, seed, spec count and gate
constants. `tests/test_pack_and_stats.py` asserts the shipped `public/data/run.json` still matches
the current sources, so any edit under `worker/world|tasks|render|gates|verify` requires a rebuild
before the tests pass. That is deliberate: a score must be traceable to the code that made the
pixels. `worker/cli.py` decides which specs ship and is not in that list yet — adding it changes
the id, so it lands with the next rebuild, not before.

## Scenes, not items, are the unit of evidence
Every accuracy in the eval is interval-estimated by resampling `scene_id` clusters
(`worker/eval/stats.py`), and each row reports the scene count it rests on. Item-level Wilson
intervals were too narrow once it was clear that 1,000+ items sit on ~130-480 dashboards.

## Scene identity is the base clean render at 16x16, not any render at 8x8
Cross-scene near-duplicates still fail G4 and the later scene leaves whole, but identity is now
judged on base clean renders only (`_scene_identity_keys` in `worker/cli.py`) and with a 16x16
dhash (`SCENE_HASH_SIZE`, `SCENE_MAX_DISTANCE = 8`). Reason: at 8x8 the hash separated layout
families, not images — 8003 and 8188 differ in every bar, series and alarm yet sat 2-4 bits apart
and 8188 was dropped, while minimal edits ran to 42. At 16x16 a re-render is distance 0 and two
distinct clean renders never came closer than 17 on run-08. Twins, OOD clones, degraded copies and
abstention bases are derived renders: 44 of the 61 scene removals in the shipped bundle were
caused by one of them, which is why the next rebuild is expected to restore those scenes.
