# METER documentation

METER builds a synthetic evaluation pack of operations dashboards, proves the answer to
every question before shipping it, and measures how well a multimodal model reads those
dashboards. The [README](../README.md) is the five-minute version; these pages are the
detail a reviewer or a lab engineer needs.

## Map

The pages follow [Diataxis](https://diataxis.fr/): four kinds of page, one job each.

| I want to… | Read |
|---|---|
| understand how the system is put together | [explanation/architecture.md](explanation/architecture.md) |
| understand how variation is produced | [explanation/variation.md](explanation/variation.md) |
| understand how an answer is proven | [explanation/answers-and-gates.md](explanation/answers-and-gates.md) |
| understand what a score means | [explanation/measurement.md](explanation/measurement.md) |
| understand why a choice was made | [explanation/decisions.md](explanation/decisions.md) |
| build and publish a pack | [how-to/build-a-pack.md](how-to/build-a-pack.md) |
| score my own model | [how-to/score-your-model.md](how-to/score-your-model.md) |
| draw a pack and grade a predictions file | [how-to/factory.md](how-to/factory.md) |
| run and grade the human audit | [how-to/audit-the-pack.md](how-to/audit-the-pack.md) |
| build the distributable a lab downloads | [how-to/package-and-ship.md](how-to/package-and-ship.md) |
| look up a flag | [reference/cli.md](reference/cli.md) |
| look up a bundle field | [reference/bundle.md](reference/bundle.md) |
| look up a number | [reference/numbers.md](reference/numbers.md) |

Reference pages carry no argument. Explanation pages carry no instructions. A how-to page
assumes you have already read the explanation it links to.

## Conventions

**Voice.** Second person for instructions ("run this"), third person for behaviour ("the
gate rejects the scene"). Present tense for what the code does today. Never "we plan to",
"will soon", or "should work" — if it does not exist, it is not written down.

**Terminology.** One word per concept, and the word is the code's word:

| Term | Means | Not |
|---|---|---|
| scene | one dashboard image and the items asked about it | "chart", "image", "sample" |
| item | one question with one answer, tied to one scene | "task" in prose (the code calls it `task`) |
| spec | the typed `DashboardSpec` a scene is rendered from | "config" |
| candidate | an item that exists but has not passed the gates | "task" |
| twin | the second item of a minimal-edit pair | "duplicate" |
| abstention unit | the missing-evidence item plus its restored twin, scored as one | "abstain item" |
| arm | one model, one endpoint, one prompt version, measured once | "run" |
| pack | the frozen bundle plus its images, named by pack id | "dataset build" |

**Generated versus hand-written.** Three pages are generated and say so in their first
line: `reference/cli.md` from `--help`, the tables inside `reference/numbers.md` and the
README from the bundle. Everything else is hand-written prose and must cite where a claim
comes from (`worker/tasks/compile.py:99`, `run.tier_a.agree`).

**Versioning.** Docs track the code on `main`, not releases. A number that changes with a
rebuild is generated, so it cannot describe an older pack; a decision that changes gets a
new entry in `explanation/decisions.md` rather than a rewrite of the old one, so a reviewer
can see what was believed when a score was produced. Pack identity lives in the bundle
(`run.pack.id`), not in a docs version number.

## How these docs are checked

| Check | Command | Fails when |
|---|---|---|
| numbers match the bundle | `python3 scripts/docs_numbers.py --check` | a generated table is older than `public/data/run.json` |
| CLI reference matches the code | `python3 scripts/docs_reference.py --check` | a flag was added, renamed or removed |
| links resolve | `python3 -m pytest tests/test_docs.py -q` | a relative link points at a file that is not there |
| counts in the README prose | same test file | the sealed count or a headline count drifted |

All three run in CI (`.github/workflows/checks.yml`), so a stale table is a red build
rather than a reader's discovery.
