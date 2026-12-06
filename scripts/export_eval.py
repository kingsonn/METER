"""Export the published eval set from the bundle.

``evals/meter-eval.jsonl`` is what the archive ships as the case list, so it has
to be a view of ``public/data/run.json`` and nothing else. It was last written
when the pack held 1,973 tasks; the shipped pack publishes 2,502. Generating it
here keeps a lab's case list and the pack it scores as the same object: the file
is derived, never hand-maintained.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "public" / "data" / "run.json"
OUT = ROOT / "evals" / "meter-eval.jsonl"


def case(task: dict[str, Any]) -> dict[str, Any]:
    tags = [task["archetype"], task["capability"], task["split"]]
    if task.get("abstain_condition"):
        tags.append("abstention")
    return {
        "id": task["id"],
        "tags": list(dict.fromkeys(tags)),
        "input": {"question": task["question"], "image": task["image"]},
        "expected": task["answer"],
        "answer_type": task["answer_type"],
        "tolerance": task["tolerance"],
        "pair_id": task["pair_id"],
    }


def export(bundle: dict[str, Any], out: Path = OUT) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = [case(t) for t in bundle["tasks"]]
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return len(rows)


def main() -> None:
    bundle = json.loads(BUNDLE.read_text())
    n = export(bundle)
    print(f"wrote {OUT.relative_to(ROOT)}: {n} cases")


if __name__ == "__main__":
    main()
