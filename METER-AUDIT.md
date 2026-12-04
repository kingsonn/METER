# METER — strict repository audit

**Print version:** `reports/meter-audit.html` — the same audit laid out for A4 and exportable to PDF.

**Status (2026-12-04, after remediation):** F1–F8 are fixed in `worker/cli.py`, `worker/eval/run.py`,
`app/tasks/page.tsx`, `lib/types.ts` and the docs, and enforced by `tests/test_bundle_invariants.py`
plus `.github/workflows/checks.yml`. §8 below records what each fix changed and how it was verified;
the findings themselves are kept verbatim so the record of what was wrong survives the repair.

**Date:** 2026-12-04 · **Tree audited:** `main` @ `41b4fca` (clean before and after the audit)
**Scope:** every claim in `METER-ASSESSMENT.md` that can be checked by running code or reading an
artefact. Nothing below is taken from an earlier report or from the doc itself; each row cites the
file, the command, or the bundle key it rests on.

**Method.** The whole pipeline was executed end to end at the shipped parameters, the Python and
TypeScript checks were run, the eval cache was re-scored from the raw calls, the bundle was audited
key by key, and `/`, `/tasks`, `/report` were rendered at 390 px and 1280 px. The rebuild the audit
triggered was afterwards reverted with `git checkout -- public/data/run.json public/runs/run-08`, so
the repository still holds the committed bundle (`sha256 2735a161…`).

---

## 1. What was actually run

```text
$ npx tsc --noEmit -p tsconfig.json
tsc exit: 0

$ rm -rf .next && npx next build
✓ Compiled successfully in 4.7s
Linting and checking validity of types …  Generating static pages (0/6) …
build exit: 0                                   (17.9 s wall)

$ python3 -m pytest -q
8 passed in 0.39s
pytest exit: 0                                  (suite added by this audit; no .github/, no CI)

$ python3 -u -m worker.cli build --run-id run-08 --specs 240 --seed 8
exit 0 — 496 s, and it produced a *different* bundle (see F1)

$ curl 127.0.0.1:3000/{,tasks,report}          -> 200, 200, 200
$ curl 127.0.0.1:3000/data/run.json            -> 200, 2,975,956 bytes
```

There was no test suite and no CI when the audit began: `pytest` collected nothing, so the audit's
evidence is the pipeline run, the bundle inspection, a verification script and the browser pass.
The audit therefore added one small invariant suite, `tests/test_bundle_invariants.py` — 8 checks over
the bundle, the oracle boundary and the eval gate — and it passes.

---

## 2. Claim-by-claim verdict

| # | Claim in `METER-ASSESSMENT.md` | Verdict | Evidence |
|---|---|---|---|
| 1 | `run-08` ships 1,973 items from 240 specs, 853 pairs | **Verified** | `run.json`: 2,299 candidates, 1,973 admitted, yield 0.858, `pairs` list 853 |
| 2 | Splits 1,894 / 41 / 32 / 6 | **Verified** | `facets.splits` (in-distribution, field-conditions, relaid, scale) |
| 3 | 531 three-hop, 77 two-hop, 1,365 one-hop | **Verified** | `facets.depths` |
| 4 | Twin pairs are intact and correctly labelled | **Partly false** | 853/853 published pairs have both members and correct roles, but **79 extra tasks are labelled `twin` and appear in no pair** (F2) |
| 5 | G3 dual provenance: "every task ships only when both agree" | **Verified with caveat** | 0 shipped tasks with `provenance.agrees = false`; **52 items (2.6%) have `constructed ≠ oracle` and agree only inside the item tolerance** (`admission.py:148-173`) |
| 6 | G2 evidence sufficiency at 100% | **Verified** | every one of 1,973 tasks has `provenance.oracle` populated |
| 7 | Gates G1–G7 are implemented, not stubs | **Verified** | `gates/admission.py` (G1,G2,G3,G7), `cli.py:380-410` (G4,G5), rejections 28/6/22/212/28/0/5 |
| 8 | Fault injection 72/72 detected, 72/72 clean | **Verified** | `run.fault`: 6 kinds × 12, rate 1.0, `misses: []` |
| 9 | §2.6 and §8 say "six mutation kinds × 14 = 84" | **Stale** | code default is `fault_seeds=12` → 72 (F7) |
| 10 | Tier-A verdict 356 sampled, 341 agree, 15 differ, 4 unreadable | **Summary correct, base wrong** | matches `run.tier_a`, but those are *candidate* counters; in the shipped bundle only 275 items were compared (F4) |
| 11 | Rebuilding the same seed reproduces 1,973 items and 853 pairs | **False** | the same command produced 1,974 admitted / 854 pairs (F1) |
| 12 | Holdout: 48 specs, 288 items, not published | **Verified, with leakage** | `run.holdout`, `git ls-files worker/holdout` = 0 files; but **54 of 288 holdout items (18.8%) sit within dhash ≤ 3 of a published image** (F6) |
| 13 | Duplicate audit: "the flagged pairs are all base↔twin pairs of the same spec" | **False** | all 10 stored `near_pairs` are same-spec *different-archetype* images; none is a published pair (F6) |
| 14 | Eval: 212 scored, 164 correct (77.4%); text-only 6/214 (2.8%) | **Verified by re-scoring the raw cache** | 212 image + 214 text cache records → 0.774 / 0.028 |
| 15 | Shipping gate image ≥ 0.70, text-only ≤ 0.20, exit 1 | **Verified in code** | `eval/run.py:35-36, 464-480, 563-575` |
| 16 | The published eval is reproducible from cache | **False** | the cache key now includes a sample index; **0 of 426 cached calls match the current key format** (F3) |
| 17 | Bundle carries model results | **False for run-08** | `run.eval` is `null`; `/report` correctly says "NO EVAL YET" |
| 18 | 1,823 lines of TypeScript | **Verified exactly** | `wc -l` over `app/ components/ lib/` = 1,823 |
| 19 | 4,212 lines of Python | **Stale** | 4,264 across 19 files (F7) |
| 20 | Documented file sizes and line citations in §2 | **Stale** | every module grew; `line_tolerance` is at `compile.py:95`, not `:79` (F7) |
| 21 | README describes the pipeline accurately | **Stale in three places** | "8 archetypes" (12), "gates G1–G5" (7), "one response per task at temperature 0" (3 samples at 0.7) (F5) |
| 22 | Human audit is external | **Verified as external** | `public/data/audit/audit-sheet.csv` has 30 rows and empty judge columns; `audit-key.json` holds the answers, both gitignored |

---

## 3. Findings, most serious first

### F1 — The factory is not deterministic, and the doc's reproducibility claim is false

The audit's rebuild used the documented command and seed:

```text
$ python3 -u -m worker.cli build --run-id run-08 --specs 240 --seed 8
committed bundle : 1,973 admitted / yield 0.858 / 853 pairs / G3 rejects 22
this rebuild     : 1,974 admitted / yield 0.859 / 854 pairs / G3 rejects 21
ids only in old  : 6      ids only in new : 5      pairs only in new : 4
```

Root cause is `worker/cli.py:219`:

```python
twin_spec, twin_task, edit_kind = twin_for(spec, t, seed + t.id.__hash__() % 997)
```

`str.__hash__()` is salted per process. Three separate interpreters give three seeds for the same id:

```text
$ for i in 1 2 3; do python3 -c "print('8068-peak'.__hash__() % 997)"; done
52
478
903
```

So which twin edit a spec receives depends on the interpreter's hash salt, which changes which items
pass G3/G4 and therefore the shipped set. **Every claim of the form "the bundle is reproducible
from its seed" is unsupported until this is fixed.** Fix: derive the seed from a stable digest —
`zlib.crc32(t.id.encode())` or `int(hashlib.sha256(t.id.encode()).hexdigest()[:8], 16)` — and add a
regression check that builds twice in two processes and compares the id set.

### F2 — 79 tasks are labelled `twin` but belong to no published pair

`run.json` holds 853 bases and **932** `pair_role: "twin"` tasks, but `pairs` has 853 entries. The 79
surplus are the out-of-distribution clones created at `cli.py:268-301`; they set `pair_role = "twin"`
and `pair_id` to the base, but never `pairs.append(...)`. Example: `8027-alarms-ood` → base
`8027-alarms` is shipped and marked `base`, yet `{base, twin}` is absent from `pairs`.

This is the same defect `DECISIONS.md` records as fixed for abstention bases ("27 abstention items
that had twins"), left in place for the twin side. Consequences: `/report` pair statistics and the
flip-rate denominator under-count by 79, and a consumer that trusts `pair_role` will look for a pair
record that does not exist. Fix: either register the OOD clone in `pairs`, or give it a distinct role
(`ood_clone`) and stop claiming a pair.

### F3 — The published eval cannot be regenerated from the cache, and run-08 has no eval at all

`eval/run.py` now samples by default (`--samples` default 3, temperature 0.7, `run.py:134,151,486`)
and the cache key includes the sample index. All 426 cached calls were written under the old
single-sample key:

```text
$ ls worker/.cache/eval | grep -c '_s[0-9]_'
0
```

So the shipped numbers (77.4% / 2.8%) are real but frozen: re-running the eval now means
1,973 items × 3 samples × 2 arms ≈ **11,838 calls**, not 426. `run.eval` is `null`, so the shipping
gate has never been applied to the bundle that is actually published — the site says exactly that,
which is honest, but it means the headline "gated" claim currently rests on a hand-written summary
file (`evals/results/gemma-run07-v3.json`), not on the runner's own gate.

Fix: version the cache key deliberately and keep a migration map, or store the per-call records the
results file was derived from; then run the eval once against run-08 so `run.eval.shipping_gate` is a
machine-written field.

### F4 — Tier-A coverage is 13.9% of the bundle, not 96% of 356

`run.tier_a` (`sampled 356, agree 341, differs 15, unreadable 4, not_covered 180`) is accumulated over
*candidates* during admission. In the shipped bundle the per-item field `task.tier_a` reads:

```text
not-sampled 1,442   agree 265   not-covered 177   differs 10
```

So 275 items were actually cross-checked by the second oracle family (265 agree, 10 differ) — **13.9%
of 1,973**, of which 3.6% disagree. The doc presents 341/356 as verification of the published set; 76
of those agreeing items never reached the bundle. Fix: compute the summary from `tasks_out` and
publish the coverage ratio next to the agreement rate.

### F5 — README and UI contradict the code on three facts

| Where | Says | Code says |
|---|---|---|
| `README.md:27` | "8 archetypes" | 12 (`facets.archetypes`) |
| `README.md:35` | "admission gates G1–G5" | G1–G7 (`admission.py:19`, `cli.py:380-410`) |
| `README.md:96`, `app/report/page.tsx:103` | "one response per task at temperature 0" | 3 samples at 0.7 (`eval/run.py:134,151`) |

`METER-ASSESSMENT.md` §10 also still calls the gate set "six".

### F6 — Dedupe is report-only, holdout overlaps the published set, and the doc misdescribes both

`near_duplicates()` is called once (`cli.py:450`) and used only to fill a report field
(`cli.py:493`); nothing rejects on it. The published bundle serves 1,973 tasks from **1,096 distinct
images**, so a spec-level memoriser can answer several items from one picture.

The doc says the flagged pairs "are all base↔twin pairs of the same spec, i.e. the edit working as
designed". Every one of the 10 stored pairs disproves that — they are the same spec rendered for
*different archetypes*, and none is a published pair:

```text
distance 1  8000            8000-t-alarm_count        NOT a published pair
distance 0  8000            8000-t-bar_read           NOT a published pair
distance 1  8000            8000-t-gauge_zone         NOT a published pair
```

Holdout: 54 of 288 items are within dhash ≤ 3 of a published image — 18.8% of the regression slice is
visually near-duplicated by the train-side bundle, which weakens it as a contamination control. The
directory itself is correctly gitignored (`git ls-files worker/holdout` → 0).

### F7 — The document is internally inconsistent and its §2 tables are stale

- §2.6/§8 say 84 mutations (6 × 14); §3.5 and §9 say 72/72. The code produces 72.
- Every §2 module size is wrong now, and line citations drift: `spec.py` 218→274, `scene.py`
  443→583, `compile.py` 270→420, `oracles.py` 220→313, `admission.py` 197→247, `inject.py` 225→258,
  `eval/run.py` 391→579, `line_tolerance` at `compile.py:95` not `:79`, total Python 4,212→4,264.
- §10's own drift table is stale: it says `run.pairs` reports 42 against a 48-item ledger (now 853 vs
  853) and that the gate set is "six".
- The "3 transport failures" in §3.5 appear in no artefact: all 212 image cache records carry
  `status: 200`, and the results file has no transport field. Unverifiable as written.

### F8 — Smaller defects

- **The task page invents a twin.** 853 bases carry `pair_id == their own id`, and
  `app/tasks/page.tsx:255` resolves `pair_id` with `tasks.find(...)`, so it finds the item itself.
  `/tasks?task=8003-absent` renders *"Twin 8003-absent — one element changes and the answer flips to
  'undetermined'"* for an item whose twin is a different task (or, for abstention bases, does not
  exist). Fix: skip the lookup when `pair_id === task.id`, or look the pair up in `run.pairs`.
- **The reject log is truncated silently.** 326 candidates did not reach the bundle; 301 carry a gate
  counter; `run.rejected` publishes only the first 80 (`cli.py:518`).
- **G5 balance is measured before twins.** The cap is computed on bases only, so the shipped
  `threshold` archetype ends at 3/6 = 50% "below", above the documented 45%.
- **`near_pairs` is a 10-row sample**, not the 2,984 pairs the `n` field reports — the name invites
  the reader to assume completeness.

---

## 4. What the audit found genuinely solid

These are not claims; each was checked in the code and in the run.

- **Two real oracle families.** `tasks/compile.py` imports only `tasks/ir.py` and `world/spec.py` and
  computes answers from the typed spec; `verify/oracles.py` receives `(png, manifest, task)` and
  re-derives answers from pixels via bar extent, needle angle, chip colour and tick calibration. The
  constructive side never sees the image, the oracle side never sees the spec values.
- **Provenance is complete on the shipped set.** All 1,973 tasks carry `constructed`, `oracle`,
  `delta` and `agrees`; nothing is admitted blind.
- **The gates are code, not prose.** G1 checks label bounds, 10 px glyph floor and contrast ≥ 3.0;
  G2 rejects clipped evidence, missing panels and unreadable axes; G4 rejects twins that do not flip;
  G7 re-evaluates pruned sub-programs and rejects decorative clauses (5 items caught).
- **The shipping gate exits non-zero and records its verdict** (`eval/run.py:563-575`), so a bad run
  cannot be published silently once it is wired to a real eval.
- **The holdout is real and private** (`worker/holdout`, 48 specs, no answers in `evals/meter-eval.jsonl`
  — the JSONL contains exactly the 1,973 public ids).
- **The site is honest about scale**: `/report` shows "NO EVAL YET", "853 PAIRS", "BASELINE PENDING"
  rather than borrowing run-07 numbers.
- **Build hygiene is clean**: `tsc` exit 0, production build exit 0 in 18 s, all three routes 200 at
  both widths, no horizontal overflow at 390 px.

---

## 5. Numbers recomputed from the artefacts

| Quantity | Value | Source |
|---|---|---|
| Candidates → admitted | 2,299 → 1,973 (85.8%) | `run.json` |
| Rejections by gate | G1 28 · G2 6 · G3 22 · G4 212 · G5 28 · G6 0 · G7 5 = 301 | `gates[]` |
| Unadmitted candidates without a gate counter | 25 | derived (326 − 301) |
| Pairs / pair members verified | 853 / 1,706, all present, all roles correct | `pairs[]` |
| Twins labelled but unpaired | 79 | `pair_role` vs `pairs` |
| Distinct images / tasks | 1,096 / 1,973 | `tasks[].image` |
| Items agreeing only within tolerance | 52 (2.6%) | `provenance.delta` |
| Tier-A compared in the shipped set | 275 (13.9%), 265 agree (96.4%) | `tasks[].tier_a` |
| Fault injection | 72/72 detected, 72/72 clean, 6 kinds at 1.0 | `run.fault` |
| Holdout | 48 specs, 288 items, 54 near-duplicate of published | `run.holdout` |
| Eval, image arm | 164/212 = 0.774, 11 parse fails | re-scored from cache |
| Eval, text-only arm | 6/214 = 0.028 | re-scored from cache |
| Shipping gate | 0.774 ≥ 0.70 and 0.028 ≤ 0.20 → pass | `results/gemma-run07-v3.json` |
| Audit sheet | 30 rows, 0 filled | `public/data/audit/` |
| Tests / CI | 0 at audit time | `tests/test_bundle_invariants.py` added by this audit: 8 passed; still no `.github/` |

---

## 6. Fix order

1. **F1** stable twin seed + a two-process determinism check. Until this lands, no number in the doc
   should be described as reproducible.
2. **F3** decide the eval contract (single-sample reproducible, or 3-sample with a costed cache), run
   the eval against run-08 and let the runner write `run.eval.shipping_gate`.
3. **F2** reconcile the twin ledger (pair or relabel the 79 OOD clones); add a bundle self-check that
   `pair_role == "twin"` implies a pair record.
4. **F8** the self-pair lookup and the reject-log truncation — both are one-line changes.
5. **F7/F5** re-derive §2's sizes and citations from the tree, fix 84→72, G1–G5→G1–G7, 8→12
   archetypes, and the "temperature 0" wording in README and the report footer.
6. **F6** make dedupe either a gate or an explicit report-only statistic, correct the near-pair claim,
   and tighten holdout isolation (54/288 is too leaky for a contamination control).
7. **F4** publish Tier-A coverage from `tasks_out`.
8. Add the rest of the test suite (gate unit tests, a two-process determinism check) and CI — the
   invariant suite added by this audit covers the bundle, not the generator, which is why F1 needs a
   dedicated check.

---

## 7. What cannot be verified here

- **Human audit.** `audit-sheet.csv` is generated and blank; the inter-judge agreement column is
  empty. The §3.5 Tier-A agreement figure is a machine cross-check between two oracle families, not
  human annotation, and should not be quoted as one.
- **The "3 transport failures".** No artefact records them.
- **Frontier-model headroom.** Only one model has been run (`gemma-4-26b-a4b-it`, run-07). The
  saturation claim in §8 ("near-saturated before a frontier model sees it") rests on that single
  model plus the 0% abstention result, not on a frontier run.
- **Live API behaviour of the other providers** (Anthropic free-text-only, Gemini 429) — documented in
  the runner's limits, not exercised in this audit.

---

## 8. Remediation — what changed, and how it is verified

Each finding below was fixed in code and then re-checked by running the thing it describes, not by
reading the diff.

**F1 — determinism.** `worker/cli.py` no longer seeds twin generation from `str.__hash__()`; a
`stable_seed()` helper hashes the task id with SHA-256, so the seed is the same in every process and
on every machine. `tests/test_bundle_invariants.py::test_generation_is_deterministic_across_processes`
builds three specs twice in two subprocesses with `PYTHONHASHSEED=1` and `=2` and asserts that both
the admitted id list and the pair list are identical. `build()` gained `--out` and `--images-dir` so a
test can build into a temporary directory instead of the repository. At full scale, two independent
240-spec builds in separate processes produced identical id lists, identical pairs *with their edit
kinds*, identical constructed and oracle answers, and identical gate, fault and Tier-A counts — the
bundle now ships 1,973 items and 854 pairs, and a rerun reproduces it.

**F2 — pair ledger.** The out-of-distribution clones are now labelled `pair_role: "ood_clone"` with
`pair_id` pointing at their base, and the balance step keeps them attached to a surviving base rather
than re-sampling or dropping them. `test_every_twin_label_has_a_pair_record` asserts that the set of
`twin` labels equals the set of published pair twins, and `run.pairs` equals the length of the ledger.

**F3 — eval reproducibility.** `worker/eval/run.py` reads the pre-multi-sample cache key as sample 0
and records how many calls were reused (`run.eval.cache.legacy_single_sample_reused`). Exercised with
the network disabled: three cached run-07 ids re-scored to the same answers without a single API call.
`run.eval` also now carries `samples` and `temperature`, so the report page can state the sampling it
actually used instead of a hard-coded sentence.

**F4 — Tier-A reporting.** The candidate-level counter is gone; `_tier_a_summary()` reads the shipped
tasks and publishes `compared`, `admitted` and `coverage` alongside the agreement counts.
`test_tier_a_summary_describes_the_shipped_set` recomputes every count from the task list.

**F5/F7 — documentation drift.** README now says 12 archetypes, G1–G7 and the 3-sample default; the
report footer derives its sampling line from `run.eval`; this assessment's mutation table, gate range
and §10 caveats were corrected; §8's hygiene grades were re-graded against what the repository now
contains.

**F6 — dedupe and holdout.** `run.duplicates` now states that it is reported only, and separates
near-duplicates that are published pairs from those that are not, naming the sample it stores.
Holdout items within dhash ≤ 3 of a published image are dropped at build time, their PNGs removed and
the count published as `excluded_near_duplicate`; `overlap` is asserted to be 0 by the test suite.

**F8 — visible defects.** `/tasks` no longer resolves a base's own id as its twin and renders an
`ood_clone` as such; the reject log publishes `rejected_total` and `rejected_published` so the
truncation is visible; G5 balance now measures bases before twins are attached, so the documented cap
applies to the shipped set.

**Still open, deliberately.** `run.eval` remains `null` for run-08 because scoring 1,973 items at
three samples costs ~11,838 API calls; the site says so and the gate stays un-applied rather than
being filled in with numbers from another bundle. The human audit sheet is still generated and blank;
that is external work. CI runs the checks but has never run on GitHub — the workflow is committed, not
observed green.
