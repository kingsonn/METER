# Run and grade the human audit

The audit is the sample a person checks by eye against the pack. It exists because a lab
should be able to verify a slice of the pack without trusting the generator, and because a
systematic error in one archetype is invisible in a headline.

## 1. Look at the sheet

```bash
head -3 public/data/audit/audit-sheet.csv
```

```
item_id,question,image,answer_key_hidden,judge_answer_1,judge_answer_2,agree_yes_no,notes
8252-absent,Are there more CRIT alarms than WARN alarms listed in the alarm table?,/runs/run-08/8252-absent.png,,,,,
8330-alarms,Count the CRIT rows in the alarm table.,/runs/run-08/8330.png,,,,,
```

One row per audited item, with the question and the image. `answer_key_hidden` is empty in
the sheet: the key lives in `data/audit/audit-key.json`, which is not published with it, so
a judge cannot copy the answer.

## 2. Have two people answer independently

For each row, a judge writes what the image says into `judge_answer_1`; a second judge, who
has not seen the first answer, writes `judge_answer_2`. Leave a row blank only if nobody has
judged it yet. When the panel or value a question needs is not drawn — an alarm table that is
absent, a gauge with no zone bands — write `undetermined`. That is the pack's answer for a
missing field; a definite guess is scored wrong. The convention is printed in the served sheet
JSON and on `/audit` because a judge who is not told it will read a missing alarm panel as "no
alarms", which is how three of this pack's first-audit misses happened.

Do not open `data/audit/audit-key.json` while filling the sheet.

## 3. Grade the sheet

```bash
python3 -m worker.cli audit-grade --sheet data/audit/audit-sheet-completed.csv
```

| Flag | Default | Meaning |
|---|---|---|
| `--sheet` | `public/data/audit/audit-sheet.csv` | the filled sheet |
| `--key` | `data/audit/audit-key.json` | the hidden key |
| `--out` | `public/data/audit/audit-grade.json` | the report the site reads |
| `--bundle` | `public/data/run.json` | where the verdict lands, as `run.audit.grade` |

The command refuses a key that does not seal every row of the sheet and says which row is
unsealed. A key from an earlier pack used to grade a finished sheet to nothing and report a
null ceiling, which reads like a completed audit.

The report is aggregate plus per-item verdicts, so the site can serve it: it carries item ids,
archetypes and pass/fail, never an answer. Two numbers matter:

- **the human ceiling** — the weaker judge's accuracy. If a careful reader cannot reach the
  pack's answer, the item is wrong for a model too;
- **judge agreement** — below 98% the answer *convention* needs fixing before any model score
  means anything.

Every miss is classified, again without revealing the answer:

| Cause | Meaning | Whose problem |
|---|---|---|
| `protocol` | a definite answer to a question the image cannot answer | the sheet's instructions |
| `off-format` | no number where a number was asked, such as a branch answered "equal" | the question's wording |
| `reading` | a number or label read differently from the key | the reader, or a hard item |
| `contested` | the item's own Tier-A cross-check called it unreadable | the item |

A `contested` row is the most useful outcome of the whole exercise: it points at the gate, not
at the reader.

## 4. What the audit does not cover

It is a sample, sized for a person to finish, and it is not the source of truth. The
constructed answer plus the pixel oracle are; the audit is the check on them. If the audit
finds a systematic disagreement in one archetype, treat it as a gate bug and read that
archetype's rejects before trusting the rest of the pack. The ceiling is measured on the
audited sample, so quote it beside the model's rate, never in place of it.

## 5. Regenerate the sheet after a rebuild

```bash
python3 -m worker.cli build --run-id run-08 --specs 480 --seed 8
```

The sheet is written by the build at `public/data/audit/audit-sheet.csv` and its key at
`data/audit/audit-key.json`. A key that does not seal every row of the shipped sheet is
refused by `audit-grade`, and `pytest tests/test_audit.py -q` fails on a sheet that points at
images the pack no longer has.

## 6. Keep the completed sheet

The completed sheet is filed at `data/audit/audit-sheet-completed.csv`, beside the key and
outside the web root. Its sha256 is recorded in `run.audit.grade.sheet`, so a claim about the
audit can be traced to the bytes that were graded.

## What this pack's audit found

<!-- generated:audit -->

| Blind audit | Result |
|---|---|
| Items audited (one per archetype) | 30 |
| Rows judged | 30 |
| Judge 1 | 21/30 (70.0%) |
| Judge 2 | 22/30 (73.3%) |
| Agreement between the two judges | 93.3% |
| Human ceiling (the weaker judge) | 70.0% |
| Misses by cause | contested 1, off-format 1, protocol 3, reading 3 |
| Items its own pixel cross-check called unreadable | 1 |
| Graded sheet | `audit-sheet-completed.csv`, sha256 `485cedfa59dc…` |

<!-- end:audit -->

- The `protocol` misses were judges writing "no alarms" for a dashboard whose alarm panel is
  absent; the fix is the convention above, not the answers.
- A label miss was a reader writing `B` for `PUMP-B`. `grade()` now accepts a bare pump letter
  when no other pump carries it; the model's recorded score is unchanged by that, re-derived
  from the stored answers.
- The `contested` item is a compositional question whose series legend is covered by the
  occlusion variant: the person could not name the series and the Tier-A cross-check had
  already called the item unreadable. It ships with a definite answer, and that is the pack's
  known soft spot.

## Related

- How a question is proven before it reaches the audit:
  [../explanation/answers-and-gates.md](../explanation/answers-and-gates.md)
- What the audit sheet contains on this pack: [../reference/bundle.md](../reference/bundle.md)
