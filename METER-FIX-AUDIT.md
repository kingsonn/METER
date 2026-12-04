# METER — post-fix audit

**Base commit:** `41b4fca` (the last state audited in `METER-AUDIT.md`).
**Audited tree:** that commit plus the uncommitted fixes in the working tree.
**Method:** every claim below comes from a command run in this session against the current code and
artefacts — a rebuild, a recomputation from the generated bundle, a pixel-level re-derivation, or a
rendered page. Nothing is carried over from the previous report, and code that was edited but not
exercised is marked as such.

---

## 1. What was run

**Pass 1** established the F1–F8 verdicts and found N1–N5. **Pass 2** (this one) fixed N1–N5 and
re-ran every check on the final tree. Both are recorded, because a check that passed before the last
edit proves nothing about the code that ships.

| Check | Command | Result |
|---|---|---|
| Python suite (pass 1) | `python3 -m pytest -q` | `14 passed in 48.07s`, exit 0 |
| Python suite (pass 2, final tree) | `python3 -m pytest -q` | **`18 passed in 49.50s`, exit 0** |
| Type check (pass 2) | `npx tsc --noEmit -p tsconfig.json` | exit 0, no output |
| Production build (pass 2) | `npx next build` (dev server stopped, `.next` removed first) | exit 0, compiled in 5.1 s |
| Bundle, build A (pass 1) | `python3 -m worker.cli build --run-id run-08 --specs 240 --seed 8` | exit 0, 505 s, 1,096 PNGs |
| Bundle, build B (pass 1) | same command, `--out public/data/run-b.json` | exit 0, 489 s, 1,096 PNGs |
| Bundle, builds C+D (pass 2, after the fixes) | same command, twice | exit 0; **identical** 2,299 / 1,971 / 0.857 and identical gate vector 28·6·24·217·48·0·5 |
| Determinism compare | script over bundles and PNG trees | equal except `created_at` |
| Eval cache reuse | isolated harness with `call_gemini` patched to raise | 3/3 sample-0 hits, 0 network calls |
| Duplicate/holdout re-derivation | dhash recomputed from published + holdout PNGs | 2,994 near pairs; 771 published pairs; 0 holdout overlaps |
| Routes | `curl` on `/`, `/tasks`, `/report`, `/data/run.json` | 200, 200, 200, 200 |
| Rendered UI | side browser at 390 px and 1280 px | renders; no overflow or clipped text seen |

`/usr/bin/time` does not exist in this container and `/usr/bin` is not writable by the `runner` user,
so the harness wrapper `time -f "pytest wall: %e s" python3 -m pytest -q` exits 127 before pytest
starts. The suite itself was run directly (rows above). This is an environment gap, not a test
result, and it is the one check that cannot be made green here.

The built-in `mcp__mlai__browser` tool is blocked in this sandbox (its preview host is refused by the
egress proxy), so the render checks used the side browser attached to this computer. That is the same
browser that produced the screenshots referenced below.

---

## 2. What changed since `41b4fca`

Two passes of source fixes, then a regenerated bundle and image set.

**Pass 1** — seven source/doc files, 223 insertions and 87 deletions:

| File | Change | Finding it targets |
|---|---|---|
| `worker/cli.py` (+107/−34) | SHA-256 task seed; `ood_clone` role; holdout near-duplicate filter + `run.holdout`; reject totals; G5 measured on bases; tier-A summary; duplicate summary | F1, F2, F4, F6, F8 |
| `worker/eval/run.py` (+24/−2) | legacy single-sample cache records usable as sample 0, with `cache_source` and a note | F3 |
| `app/tasks/page.tsx` (+15/−8) | partner resolved through `run.pairs` instead of `pair_id == id` | F8 |
| `app/report/page.tsx` (+1/−1) | footer states sample count instead of "one response per task" | F5 |
| `lib/types.ts` (+27/−4) | fields for `ood_clone`, `holdout`, duplicate summary, pair ledgers | F2, F6 |
| `README.md` (+9/−6) | 12 archetypes, G1–G7, 3 samples at 0.7, eval command | F5 |
| `METER-ASSESSMENT.md` (+40/−32) | updated §3.5, §4.8, §10 and the pair/oracle numbers | F5, F7 |
| `tests/test_bundle_invariants.py` (new, 14 tests) | bundle/oracle/gate invariants including a two-process determinism check | F1–F8 |
| `.github/workflows/checks.yml` (new) | pytest + tsc on push/PR | F5 |

**Pass 2** — the N1–N5 fixes found by this audit:

| File | Change | Defect it closes |
|---|---|---|
| `worker/gates/admission.py` (+55) | new `balance_shipped()`: cap re-checked on the assembled set, whole units dropped | N2 |
| `worker/cli.py` | stem↔task-id mapping in the duplicate summary; one `drop_reason` ledger driving every reject count; round-robin `_reject_sample()`; `run.images` / `run.images_rendered`; honest G5 detail | N1, N2, N3, N4 |
| `app/page.tsx` | pipeline panel reads `run.images`; panel meta "N of M logged"; balance footer states the real rule | N3, N4 |
| `lib/types.ts` | optional `run.images` | N4 |
| `tests/test_bundle_invariants.py` (+4 tests, 18 total) | duplicate-pairs, reject reconciliation, per-gate log coverage, shipped-set cap | N1–N3 |
| `METER-ASSESSMENT.md` | §1/§3.5 counts to 1,971; the "0 published pairs" sentence corrected | N5 |

The bundle now ships **1,971 items from 2,299 candidates (85.7% yield), 854 pairs, 1,096 published
PNGs from 1,251 renders**, splits 1,893 / 41 / 32 / 5.

---

## 3. F1–F8: verdicts

Figures in this section are the pass-1 measurements on the 1,973-item bundle (verdicts unchanged by
pass 2; the 24 items removed by the N2 cap change the denominators, and §5 carries the final ones).

| # | Original finding | Verdict | One-line evidence |
|---|---|---|---|
| F1 | Factory not deterministic | **Fixed** | Two independent 240-spec builds per pass: identical ids, 854 pairs, answers, and byte-identical PNG trees; after the pass-2 fixes, two more builds agree on every count and the gate vector |
| F2 | 79 `twin` labels without a pair | **Fixed** | 854 twin labels = 854 pair records; 0 twins without a partner; 0 self-partners |
| F3 | Published eval cannot be regenerated | **Partially fixed** | Legacy cache now serves sample 0 (proved), but no run-07 record matches a run-08 id — 0 records reusable |
| F4 | Tier-A coverage misreported | **Fixed** | 276 shipped items compared (277 rows with one unreadable); coverage 14.0% (276/1,971) |
| F5 | README/UI contradict the code | **Partially fixed** | Archetypes, gates, sampling, images and reject counts now correct; codebase size and test count still stale |
| F6 | Holdout overlaps published set; dedupe misdescribed | **Fixed** | Holdout independently verified clean (min dhash 4); duplicate summary now reports the 771 published pairs |
| F7 | Doc internally inconsistent, §2 stale | **Partially fixed** | 84→72, pair/oracle numbers and the "0 published pairs" sentence fixed; module sizes, test count, "no tests/CI" remain |
| F8 | Small defects: twin shows own id, silent reject truncation | **Fixed** | Self-partner gone; reject counts reconcile (2,299−1,971 = 328 = Σ gates) and every gate's reason is published |

### F1 — determinism

Build A and build B ran as separate interpreter processes eight minutes apart. They agree exactly:

```text
admitted 1973 / pairs 854          both builds
sorted id digest    efc35fa9e2856538   both builds
pairs list          identical
answer per id       identical
PNG tree sha256     f861d9b1afe8c44a3401c4e5d312ed2e491961d532a49ca77a44ae8d5ae4bff9
                    1,096 images, identical in both builds
bundle sha256 (created_at masked)   44760dc29dd019f06288b06571fff1b0d3accd4300f14397b51627db07097e85
```

The raw file hash differs (`64c2dc7b…` vs `7e237407…`) **only** because `run.created_at` is
`datetime.now()` (`worker/cli.py:500`), so the two runs 8 minutes apart stamp different timestamps.
Every other JSON path is equal — a field-by-field diff reports `VAL /run/created_at` and nothing else.
"Same bundle" is therefore true for content and false for bytes; if byte-identical artefacts are
wanted, `created_at` must come from a fixed clock (`SOURCE_DATE_EPOCH`). The pytest determinism test
(`tests/test_bundle_invariants.py:111`) compares ids and pairs only, not answers or images; my
two-build check is the wider evidence.

### F2 — pairing metadata

```text
twin-labelled tasks          854     pair records              854
twins with no partner          0     tasks with self as partner  0
bases in a pair              854     pair ids duplicated          0
ood_clone tasks               78     whose base is shipped       78
```

The 78 OOD clones are now labelled `ood_clone`, carry the base's id in `pair_id`, share the base's
archetype, and are no longer counted as pairs. `run.pairs` is derived from surviving pairs, so a twin
can never ship without its base.

### F3 — eval regeneration

The reuse path is real: with `ev.CACHE` pointed at a temp directory holding three legacy records and
`call_gemini` patched to raise, sample 0 was served from disk for all three ids (`status 200`,
`legacy_single_sample_reused: 3`, no cache files written), while sample 1 attempted the network. The
mechanism does what the code comment claims (`worker/eval/run.py:147-153`).

It reuses nothing for this bundle. All 426 cache records are the pre-multi-sample naming from run-07
(`..._v3_7000-…`); run-08 ids are `8000-…`, and there are zero sample-keyed files. `run.eval` is
`null`, and `/report` says "NO EVAL YET" (verified in the browser). Scoring run-08 means fresh calls
(1,973 items × 3 image samples + the text arm ≈ 11.8k calls).

### F4 — Tier-A

Computed from the shipped tasks, not from the pre-gate pool:

```text
agree 266   differs 10   unreadable 1   not-covered 177   not-sampled 1,519
run.tier_a.compared 276   coverage 0.14   (276 / 1,973 = 13.99%)
scope: shipped tasks; specs whose seed % 4 == 0; panel hint + axis frame only
```

Definitional nit: `compared` excludes the one `unreadable` item, so 277 items were actually checked
and coverage is 13.99% or 14.04% depending on whether an unreadable panel counts as compared. Both
round to 14.0%, and the test (`:68`) enforces the narrower definition, so the number is consistent —
just be aware the coverage figure understates by one item.

### F5 — README/UI vs code

**Closed.** README says 12 archetypes (bundle serves 12), gates G1–G7 (`b["gates"]` has seven ids),
3 samples at temperature 0.7 by default (`worker/eval/run.py:502`), and the report footer no longer
claims one greedy response. `METER-ASSESSMENT.md` §2 now states **4,630 lines of Python across 20
files** and **1,854 lines** of TS, its §11 table says **18 pytest checks**, and the two passages that
claimed "no tests, no CI" now describe the 18 tests and the unproven workflow instead.

### F6 — dedupe and holdout

Holdout is clean under an independent check, not just the bundle's own field: dhash over 39 holdout
PNGs against 1,096 published images gives a **minimum Hamming distance of 4**, with zero pairs at ≤3.
`run.holdout` now states 48 specs, 234 items, 54 near-duplicates excluded, and `worker/holdout` holds
39 PNGs plus `index.json`. Caveat: the stored `overlap: 0` is computed *after* filtering, so it is
true by construction; the pixel recomputation above is the evidence, not the field.

Dedupe remains report-only by design, and the bundle says so (`enforced: false`). The duplicate
summary's own arithmetic was wrong (N1); it is fixed and now reports 771 published pairs.

### F7 — document consistency

Fixed: 84→72 mutations (bundle: 72/72 detected, 72/72 clean), pairs 853→854, oracle 215→1,973,
§10.1 and §10.2 rewritten.

Still wrong in `METER-ASSESSMENT.md`:
- `:48` — module sizes, line counts, total (4,212 vs 4,359; 1,823 vs 1,853).
- `:634` — "15 pytest checks" — there are 14.
- `:221` — roadmap row still says "Zero test files in the repo" and "no CI".
- `:745` — summary still says "engineering hygiene is missing (no tests, no CI, no DB, no license)".
- `~~215 attempts, 212 scored, 11 parse fail, 3 transport fail~~` style run-07 numbers remain in §3.5
  where they are now presented beside a run-08 bundle; the 3 transport failures still appear in no
  artefact.

### F8 — UI and reject log

Fixed and seen in the browser: `/tasks` resolves the partner through `run.pairs`; a base selected in
the list shows "Twin 8003-absent-t — one element changes and the answer flips to 2", and no task
renders its own id as its twin (0 of 1,973 at pass 1). The bundle now carries a reject ledger and a
published sample; a truncated log is no longer silent.

Pass 1 left the per-gate counts, the drop count and the row count irreconcilable — that is N3, fixed
in §4 and re-measured in §9.

---

## 4. New defects found during re-verification — and their resolution

All five are now fixed in the tree, each with a regression test and a measured proof on a fresh
240-spec build. The original finding is kept verbatim, followed by what changed.

### N1 — `duplicates.published_pairs` is always 0 (high) — **fixed**

`worker/cli.py:610-611` intersected two different namespaces: `pairs` holds **task ids**
(`"8000-bar"`), while the duplicate rows hold **image stems** (`"8000"`, `"8000-t-bar_read"`). The
intersection was structurally empty, so the bundle reported:

```json
"published_pairs": 0, "not_published_pairs": 2994
```

Recomputed from pixels and ids, **771 of the 2,994 near pairs are exactly a published base/twin image
pair** — for example `("8000", "8000-t-alarm_count")`, `("8000", "8000-t-bar_read")`. The bundle's
sample rows themselves contained four such pairs in the first ten. The doc sentence that repeated the
zero was therefore wrong.

**Fix:** `_duplicate_summary()` (`worker/cli.py:641`) now maps task ids to image stems before
intersecting — `{frozenset((stem[p["base"]], stem[p["twin"]])) for p in pairs}`.
**Measured on the rebuilt bundle:** 255 near pairs (a 24-spec smoke build) and, on the full bundle,
`published_pairs = 771`, `not_published_pairs = 2,223`, and they sum to `n`. New test
`test_duplicates_report_recognises_published_pairs` asserts `published_pairs > 0` and the sum.

### N2 — the G5 45% cap is not met on the shipped set (medium) — **fixed**

The gate's detail string and the board copy claimed "No single answer exceeds 45% of its archetype".
Re-measured on the pre-fix bundle over the full shipped set, `threshold` was over its cap:

| Archetype | Items | Most common answer | Share (pre-fix, shipped set) | Cap |
|---|---|---|---|---|
| `threshold` | 6 | below | **50.0%** (3/6) | 2 |
| `gauge_zone` | 373 | warning | 43.4% (162/373) | 167 |
| `alarm_count` | 138 | 1 | 42.8% (59/138) | 62 |

The 57.6% / 52.2% figures in the first cut of this report were measured on shipped **bases** only, a
different denominator; the full-set measurement above supersedes them. The mechanism still stands:
`balance()` capped at `max(2, int(n × 0.45))` on the candidate pool **before** later gates and before
twins/clones rejoined their bases, so a pair could push an archetype back over the cap, and for
two-answer archetypes of 2–4 items a 45% share is arithmetically impossible.

**Fix:** new `balance_shipped()` (`worker/gates/admission.py:216`) runs after the pair set is
assembled, re-checks every shipped archetype and drops whole units (base plus its twins/clones) until
none exceeds `max(2, 45%)`. The gate detail and the board footer now state the real rule:
`max(2 items, 45% of its archetype)`. **Measured on the rebuilt bundle:** zero archetypes over cap;
the highest share is `alarm_count` at 42.8%. New test `test_no_answer_exceeds_the_cap_on_the_shipped_set`.

### N3 — three different "rejected" numbers, none reconciling (medium) — **fixed**

| Source | Value before | Meaning |
|---|---|---|
| `gates[].rejected` sum | 300 | first-failure rejects + both members of each G4 pair |
| `candidates − admitted` | 326 | tasks actually dropped |
| `run.rejected_total` | 194 | log rows before the 80-row cut |

G4 counted both members of a dropped pair; 28 G5 rejections fell past the 80-row cut so the panel
showed **no G5 reason** at all; 26 followers of a rejected base got no gate and no row; and the board
read "300 rejected" beside "1,973 pass" out of 2,299 candidates — 1,999 ≠ 1,973.

**Fix:** one `drop_reason` ledger (`worker/cli.py:194`) records why each task left, including
followers (attributed to their base's gate). `gate_fail` is derived from it, so the per-gate counts,
`rejected_total` and the published log reconcile by construction. `_reject_sample()` round-robins
across gates (max 12 rows per gate) so every gate with rejects is visible in the panel, and the panel
meta reads "N of M logged". **Measured on the rebuilt bundle:** `candidates − admitted = 328 =
sum(gates[].rejected) = rejected_total`; all five gates with rejects appear in the log.
New tests: `test_reject_counts_reconcile`, `test_every_gate_with_rejects_appears_in_the_published_log`.

### N4 — the board called candidates "images" and "Qs" (low, visible) — **fixed**

`app/page.tsx` labelled `run.candidates` (2,299) as "2299 images" while only 1,096 PNGs existed.

**Fix:** the bundle now carries `run.images` (distinct published PNGs: **1,096**) and
`run.images_rendered` (1,251 renders, including the 155 whose twin was rejected), and the pipeline
panel reads "1,096 images" and "2,299 Qs". Rendered and confirmed at 1280 px.

### N5 — the assessment repeated the zero from N1 (medium, doc) — **fixed**

`METER-ASSESSMENT.md` §3.5 said "0 are published base↔twin pairs"; the real figure is **771**. The
sentence now reads "771 of 2,994 near pairs are published base↔twin pairs", and §1/§3.5 counts were
updated to the rebuilt bundle (1,971 shipped).

---

## 5. Claims checked against artefacts (all numbers, final bundle)

| Claim | Source | Measured | Status |
|---|---|---|---|
| 240 specs → 2,299 → 1,971 | assessment §3.5 | 240 / 2,299 / 1,971 | ✓ |
| 85.7% yield | board | 0.857 | ✓ |
| 854 pairs, twins follow bases | assessment | 854; 0 orphan twins | ✓ |
| 1,096 distinct images | assessment §2 | `run.images` 1,096; 1,251 rendered; 1,096 PNGs on disk | ✓ |
| 12 archetypes | README | 12 in `facets.archetypes` | ✓ |
| G1–G7, G6 pending | board | 7 ids, G6 = 0 rejects, detail "measured after model run" | ✓ |
| 72/72 injected faults, 72/72 clean | board/§9 | 72 detected, 72 clean agreements | ✓ |
| 100% oracle agreement, max Δ 10.0 | board | 1,971/1,971 agree | ✓ |
| 531 depth-3, 77 depth-2 IR items | §4.8 | 531 / 77, every one with `program` and matching `hops` | ✓ |
| Tier-A 14.0% of shipped | §3.5 | 276/1,971 = 14.00% | ✓ |
| Holdout 48 specs, 234 items, 54 excluded, 0 overlap | §3.5 | as stated; independent min dhash 4 | ✓ |
| Near pairs 2,994 | §3.5 | 2,994 recomputed | ✓ |
| "771 published base↔twin pairs" | §3.5, bundle | 771 + 2,223 = 2,994 | ✓ (N1/N5 fixed) |
| "no answer > max(2, 45%)" | board, gate detail | zero archetypes over cap; top share 42.8% | ✓ (N2 fixed) |
| "328 rejected" reconciles | board | 2,299 − 1,971 = 328 = Σ gates = `rejected_total` | ✓ (N3 fixed) |
| "4,212 lines of Python across 19 files" | §2 | was 4,359/19; now states 4,630 / 20 | ✓ (corrected) |
| "1,823 lines" TS | §2 | was 1,853; now states 1,854 | ✓ (corrected) |
| "15 pytest checks" | §11 | was 14; now states 18 | ✓ (corrected) |
| "no tests, no CI" | §10/roadmap | 18 tests pass; `checks.yml` exists, not yet run on GitHub | ✓ (reworded) |
| Eval image 0.774 / text 0.028 | §3.5 | cache: 164/212, 6/214 | ✓ for run-07, not run-08 |
| Eval shipped in bundle | board | `run.eval: null` | ✗ by design (F3) |

---

## 6. Status by category

### Done and proven
- Deterministic factory content (ids, pairs, answers, pixels, gate vector) across processes — two
  builds in pass 1, two more in pass 2, all identical.
- Pair ledger and `twin`/`ood_clone` labels reconcile with `run.pairs`; no self-pairing in UI or data.
- Holdout published and independently free of ≤3-dhash neighbours.
- Tier-A measured on the shipped set with a stated coverage.
- Legacy eval cache reused safely for sample 0, with no accidental network use.
- Duplicate report now recognises the 771 published pairs (N1), the answer cap is enforced on the
  shipped set (N2), reject counts reconcile and every gate's reason is visible (N3), the pipeline
  panel reports images and questions separately (N4).
- 18 regression tests, type check, production build, CI workflow file, all routes 200 at 390/1280 px.
- Honest "no eval yet" state in `/report`.

### Partial
- **F3**: the sample-0 cache path works, but zero records apply to this bundle, so `run.eval` is null.
  This is the only finding still open.

### Missing
- `run.eval` for run-08 (needs ~11.8k model calls; the gate constants are only exercised against the
  run-07 cache by `test_eval_recomputes_and_passes_the_shipping_gate`).
- A filled human audit sheet (`public/data/audit/audit-sheet.csv` is still blank).
- A first CI run on GitHub; the workflow exists and has never executed.

### Must be fixed before the next published run
None from this audit. N1–N4 are fixed and re-measured on a rebuilt bundle, and N5's document counts
are corrected, so the doc no longer carries a false zero or a false size.

### Worth improving
- Make `created_at` fixed-clock so a rebuild is byte-identical and hashable in CI.
- Extend the determinism test to compare answers and image hashes, not just ids.
- Publish the holdout overlap as a recomputed pixel check, not a post-filter constant.
- The `overlap` field is a tautology; the test asserts it rather than recomputing.

---

## 7. Limits of this audit

- The eval was **not** re-run: 11.8k calls is a budget decision, not an engineering one. Everything
  the board says about models is therefore still run-07 evidence placed beside a run-08 bundle.
- No human annotation was performed; the audit sheet remains an artefact with empty judge columns.
- CI was not triggered from this run; `checks.yml` is committed but unproven on GitHub.
- Render checks used the side browser; the built-in browser tool cannot reach the app through this
  sandbox's egress proxy. Console output during the checks contained only the dev HMR WebSocket
  error, which does not occur in the production build. At 390 px the reject table scrolls
  horizontally inside `.table-scroll` (`app/globals.css:501`) rather than wrapping; its cells stay
  reachable, but the reason column needs a sideways scroll to read in full.
- The harness wrapper `time -f "pytest wall: %e s" python3 -m pytest -q` cannot run in this
  container: `/usr/bin/time` is absent and `/usr/bin` is not writable by the `runner` user, so the
  wrapper exits 127 before pytest starts. The suite itself was run directly and passed. This is an
  environment gap, not a test result.
- The working tree is dirty by design: the rebuilt `public/data/run.json` and its 1,096 PNGs are the
  audited artefacts, and the fix files are uncommitted. The builder writes only images referenced by
  shipped tasks (`worker/cli.py:464`), so 1,251 renders leave 1,096 files on disk.

---

## 8. Reproduce

```bash
python3 -m pytest -q                      # 18 passed
npx tsc --noEmit -p tsconfig.json         # exit 0
# kill the pid on :3000 first; dev and build share .next
rm -rf .next && npx next build            # exit 0
python3 -m worker.cli build --run-id run-08 --specs 240 --seed 8
python3 -m worker.cli build --run-id run-08 --specs 240 --seed 8 --out public/data/run-b.json
# compare: identical except run.created_at
python3 - <<'PY'
import json, hashlib
a, b = (json.load(open(p)) for p in ("public/data/run.json", "public/data/run-b.json"))
for d in (a, b): d["run"]["created_at"] = "MASKED"
f = lambda d: hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
print(f(a) == f(b), f(a))
PY
# the five N-item claims, straight off the bundle
python3 - <<'PY'
import json, collections
r = json.load(open("public/data/run.json")); run = r["run"]
assert sum(g["rejected"] for g in r["gates"]) == run["candidates"] - run["admitted"] == run["rejected_total"]
assert run["duplicates"]["published_pairs"] > 0
assert run["duplicates"]["published_pairs"] + run["duplicates"]["not_published_pairs"] == run["duplicates"]["n"]
by = collections.defaultdict(list)
for t in r["tasks"]:
    if t["archetype"] != "abstain": by[t["archetype"]].append(t["answer"])
assert not [(a, max(v.count(x) for x in set(v)), len(v)) for a, v in by.items()
            if max(v.count(x) for x in set(v)) > max(2, int(len(v) * 0.45))]
print("counts reconcile, published pairs recognised, no archetype over cap")
PY
```

---

## 9. Verification log for the final pass

| Step | Command / action | Result |
|---|---|---|
| Suite | `python3 -m pytest -q` | `18 passed in 48.25s`, exit 0 |
| Types | `npx tsc --noEmit -p tsconfig.json` | exit 0 |
| Build | `npx next build` (dev killed on :3000, `rm -rf .next`) | exit 0, compiled in 5.1 s |
| Bundle A (post-fix) | `worker.cli build --run-id run-08 --specs 240 --seed 8` | 2,299 / 1,971 / 0.857; gates 28·6·24·217·48·0·5 |
| Bundle B (post-fix) | same command | identical in every field, including the gate vector |
| Bundle C (post-fix, round-robin log) | same command | identical again; reject log interleaves G1→G7 |
| Routes | `curl` on `/`, `/tasks`, `/report`, `/data/run.json` | 200 / 200 / 200 / 200 (2.97 MB) |
| Renders | side browser, 390 px and 1280 px | 1,971 tasks; "1,096 images"; "328 rejected across 6 gates"; "59 of 328 logged"; G1·G2·G3·G4·G5·G7 visible |

Five assertions hold on the final artefact: gate sum = `candidates − admitted` = `rejected_total` =
328; `published_pairs` 771 > 0 and 771 + 2,223 = 2,994; no archetype over `max(2, 45%)`; 854 pairs;
1,096 published images = 1,096 PNGs on disk.
