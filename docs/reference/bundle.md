# Bundle reference

`public/data/run.json` is the product. This page lists what is in it and what each field
means. Every count quoted here is generated elsewhere — see
[numbers.md](numbers.md) — and the file is the source of truth for all of them.

Top level: `schema_version`, `run`, `gates`, `rejects`, `facets`, `tasks`, `pairs`,
`rejected`.

## `run` — the pack's own record

| Field | Type | Meaning |
|---|---|---|
| `id`, `label` | string | run name, e.g. `run-08` |
| `created_at` | ISO-8601 | when the build finished |
| `seed` | int | the run seed; with `specs`, reproduces the pack |
| `pack` | object | `id`, `version`, `seed`, `specs`, `gate_version`, `generator_sha256`, `sources[]`, `note` |
| `specs` | int | specs generated |
| `candidates` | int | items compiled from those specs |
| `admitted` | int | items published |
| `yield` | float | `admitted / candidates` |
| `images`, `images_rendered` | int | published images, images drawn (clean plus variant renders) |
| `scenes` | object | `n`, `items`, `per_scene` (min/p50/p90/max), `histogram`, `note` |
| `pairs` | int | minimal-edit twin pairs published |
| `abstain_items` | int | abstention items — always twice the number of units |
| `fault` | object | `mutations`, `detected`, `detection_rate`, `clean_checks`, `clean_agreement`, `seeds` |
| `tier_a` | object | `agree`, `differs`, `unreadable`, `compared`, `coverage`, `scope` |
| `duplicates` | object | `published_pairs`, `sibling_pairs`, `cross_scene_pairs`, hash settings |
| `holdout` | object | `n_specs`, `n_items`, `excluded_near_duplicate`, `overlap`, `max_hamming`, `location` |
| `splits` | list | per split: scene count and item count |
| `mix` | object | `declared` shares, `variant_target`, `slots`; the shipped shares are counted from `tasks[]` |
| `baseline` | object | the text-only arm the gate compares against, in the same shape as `models[]` |
| `image_size` | `[w, h]` | the canvas every render uses |
| `rejected_total`, `rejected_published` | int | rejected candidates, and those belonging to published scenes |
| `audit` | object | `sheet`, `n`, `key`, plus `grade`: the scored human audit (`n_items`, `judged`, `agreement`, `per_judge`, `human_ceiling`, `causes`, `contested`, `disagreements`, `sheet.sha256`, `graded_at`) |
| `calibration` | object | item difficulty (`k`, `n`, `b`) with `method`, `status`, `note`; provisional until several models share the items |
| `eval` | object or `null` | the measurement; `null` means nobody has scored this pack |

### `run.eval`

| Field | Meaning |
|---|---|
| `evaluated_at`, `prompt_version`, `samples`, `temperature` | provenance of the measurement |
| `sample_n` | items the arm was drawn from |
| `models[]` | one image arm per model |
| `baselines[]` | the text-only control on the same items |
| `shipping_gate` | `min_accuracy`, `max_text_only_accuracy`, `passed`, `blocked_by` |
| `limits[]` | plain-language statements of what the run does and does not claim |
| `sealed` | the sealed-arm result, when `--sealed` has been run |

An arm (`models[]` or `baselines[]`) carries `model`, `label`, `provider`, `base_url`,
`prompt_version`, `mode` (`image` or `text-only`), `n`, `attempted`, `skipped`, `samples`,
`temperature`, `n_scenes`, `correct`, `accuracy`, `ci_low`, `ci_high`, `pass1`,
`maj3_accuracy`, `median_latency_ms`, `tokens_in`, `tokens_out`, `cost_usd`,
`parse_failures`, `transport_failures`, and the breakdowns `by_archetype`, `by_capability`,
`by_split`, `by_variant`, `pairs`, `abstain`, `abstain_quadrant`, `answers[]`.

## `tasks[]` — one item

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `<scene>-<archetype>`, unique |
| `archetype` | string | the question family (see below) |
| `capability` | string | the capability the item measures |
| `depth` | int | 1 for a single read, 2+ for a composite |
| `hops` | list or null | the typed hops of a composite question |
| `program` | object or null | the typed expression the answer came from |
| `split` | string | `in-distribution`, `field-conditions`, `annotation-off`, `layout-shift`, `axis-shift` |
| `scene_id`, `variant` | string | the scene, and the variation it carries (`clean` for none) |
| `question` | string | the text a model sees |
| `answer` | string | the graded answer |
| `answer_type` | string | `number`, `label`, `abstain` |
| `tolerance` | float or null | how far a numeric answer may be |
| `image` | string | path under `public/`; the file exists or the item does not ship |
| `pair_id`, `pair_role` | string or null | the pair, and `base` or `twin`; null when the partner was rejected |
| `abstain_condition` | string or null | `blank`, `occluded`, `field_absent`, `contradiction` |
| `provenance` | object | `constructed`, `oracle`, `delta`, `agrees`, `tier_a` |
| `tier_a` | string or null | the second read's answer, when the scene was in the tier-A sample |
| `checks` | list | one `{gate, name, passed, detail}` per gate |
| `registry` | object | the labels and units the question refers to |
| `status` | string | `admitted` for every published item |

### Archetypes

| Archetype | Asks |
|---|---|
| `bar_read` | the value of a named bar |
| `bar_rank` | which of two bars is higher |
| `bar_above_peak` | how many bars exceed the line's peak |
| `line_peak` | the peak value of the series |
| `series_higher_peak` | which series peaks higher |
| `gauge_zone` | which band the needle is in |
| `gauge_gated_rank` | a ranking that only counts when a lamp state allows it |
| `alarm_count` | how many rows of a kind are in the alarm table |
| `alarm_gated_lights` | an alarm count that depends on lamp state |
| `light_count` | how many lamps are lit |
| `threshold` | whether the peak is above the limit line |
| `abstain` | evidence the image does not contain; answer `undetermined` |
| `abstain_restored` | the same question with the evidence present |

`abstain` and `abstain_restored` ship as pairs, which is why both rows appear in the
archetype table.

## `pairs[]` — a twin pair

| Field | Meaning |
|---|---|
| `base`, `twin` | the two task ids |
| `archetype` | the question family the pair measures |
| `edit` | the single edit that separates them, e.g. `evidence-restored:blank` |

The pair's role for each item is on the item (`pair_role`), and `run.pairs` equals
`len(pairs)`. Items whose partner was rejected ship with a null `pair_id` — that is the
honest state, not an omission.

## `gates[]`, `rejects[]` and `rejected[]` — what was refused

- `gates[]` — one row per gate: `id`, `name`, `rejected`, `detail`.
- `rejects[]` — the same counts grouped per gate with `examples[]`
  (`task_id`, `archetype`, `gate`, `detail`), so a reader sees a concrete refusal.
- `rejected[]` — every rejected candidate individually, in that same shape. These are the
  items that existed and were not shipped.

## `facets` — counts for the console

`archetypes[]`, `depths[]`, `capabilities[]` and `splits[]`, each `{name, n}`, so the item
browser can render filters without walking the full `tasks[]` array.

## Invariants a reader can check

These hold on every published bundle and are asserted in `tests/`:

- every `tasks[].image` resolves to a file under `public/`;
- `abstain_items` is twice the number of abstention units;
- `pairs` equals the number of surviving pairs, and `pair_role` is null where a half was
  rejected;
- `admitted == len(tasks)` and `pairs == len(pairs)`;
- `pack.id` matches the current generator sources and gate constants;
- no task carries a rejected status.
