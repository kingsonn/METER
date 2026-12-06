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
has not seen the first answer, writes `judge_answer_2`. Leave a row blank if the image does
not say — `undetermined` is a real answer, not a missing one.

Do not open `data/audit/audit-key.json` while filling the sheet.

## 3. Grade the sheet

```bash
python3 -m worker.cli audit-grade --sheet public/data/audit/audit-sheet.csv
```

| Flag | Default | Meaning |
|---|---|---|
| `--sheet` | `public/data/audit/audit-sheet.csv` | the filled sheet |
| `--key` | `data/audit/audit-key.json` | the hidden key |
| `--out` | `public/data/audit/audit-grade.json` | the report; also printed |

The report is per archetype, plus agreement between the two judges where both answered. Two
numbers matter:

- **agreement with the key** — the pack's own correctness on a human-checked slice;
- **judge agreement** — where the humans disagreed, which usually means a question is
  ambiguous rather than that a label is wrong.

A row where both judges agree but the key disagrees is the most useful outcome of the whole
exercise: it points at a generator bug, not a typo.

## 4. What the audit does not cover

It is a sample, sized for a person to finish, and it is not the source of truth. The
constructed answer plus the pixel oracle are; the audit is the check on them. If the audit
finds a systematic disagreement in one archetype, treat it as a gate bug and read that
archetype's rejects before trusting the rest of the pack.

## 5. Regenerate the sheet after a rebuild

```bash
python3 -m worker.cli build --run-id run-08 --specs 480 --seed 8
```

The sheet is written by the build at `public/data/audit/audit-sheet.csv` and its key at
`data/audit/audit-key.json`. A sheet from an older pack points at images that no longer
exist, so `pytest tests/test_audit.py -q` fails rather than letting a judge grade a stale
sheet.

## Related

- How a question is proven before it reaches the audit:
  [../explanation/answers-and-gates.md](../explanation/answers-and-gates.md)
- What the audit sheet contains on this pack: [../reference/bundle.md](../reference/bundle.md)
