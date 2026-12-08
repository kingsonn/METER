"""Write a build as a dataset: items.jsonl, the images, a manifest and a card.

The factory's output has to be a thing a lab can point at, not the web app's
own ``run.json``: one JSON object per item with the question, the answer and the
relative path of the image it is about, plus a manifest that carries the pack id
and the hashes that make the build traceable. Nothing here re-derives an answer;
every field comes from the bundle, so an exported item and the item the report
shows are the same record.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from worker.eval import loading

ROOT = Path(__file__).resolve().parents[1]

# Published with every item: what the grader needs, and the provenance that says
# how the answer was reached. Gate bookkeeping (tier_a, registry, checks) stays in
# the bundle, where the report can show it beside the gates that used it.
ITEM_FIELDS = (
    "id",
    "scene_id",
    "split",
    "archetype",
    "capability",
    "depth",
    "hops",
    "variant",
    "pair_id",
    "pair_role",
    "abstain_condition",
    "question",
    "answer",
    "answer_type",
    "tolerance",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image_relpath(task: dict[str, Any], root: Path) -> str:
    """The image path as the dataset carries it: relative to the export root."""
    location = loading.image_path(task, root)
    try:
        return str(location.resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(location)


def item(task: dict[str, Any], root: Path, *, hashes: bool = True) -> dict[str, Any]:
    row = {field: task.get(field) for field in ITEM_FIELDS}
    rel = image_relpath(task, root)
    row["image"] = rel
    if hashes:
        path = loading.image_path(task, root)
        row["image_sha256"] = sha256_file(path) if path.exists() else None
    row["provenance"] = task.get("provenance")
    return row


def write_items(bundle: dict[str, Any], root: Path, out: Path, *, hashes: bool = True) -> dict[str, Any]:
    missing: list[str] = []
    n = 0
    with out.open("w") as fh:
        for task in bundle["tasks"]:
            row = item(task, root, hashes=hashes)
            if row["image_sha256"] is None and hashes:
                missing.append(task["id"])
            fh.write(json.dumps(row, sort_keys=True) + "\n")
            n += 1
    return {"items": n, "missing_images": missing}


def counts(bundle: dict[str, Any]) -> dict[str, Any]:
    tasks = bundle["tasks"]
    scenes = {t["scene_id"] for t in tasks}
    pairs = {t["pair_id"] for t in tasks if t["pair_role"] == "base"} & {
        t["pair_id"] for t in tasks if t["pair_role"] == "twin"
    }
    by_split: dict[str, int] = {}
    for t in tasks:
        by_split[t["split"]] = by_split.get(t["split"], 0) + 1
    by_arch: dict[str, int] = {}
    for t in tasks:
        by_arch[t["archetype"]] = by_arch.get(t["archetype"], 0) + 1
    return {
        "items": len(tasks),
        "scenes": len(scenes),
        "pairs": len(pairs),
        "abstain_items": by_arch.get("abstain", 0),
        "variants": sum(1 for t in tasks if t["variant"] not in (None, "", "clean")),
        "by_split": dict(sorted(by_split.items())),
        "by_archetype": dict(sorted(by_arch.items())),
    }


def manifest(
    bundle: dict[str, Any],
    *,
    items_path: Path,
    root: Path,
    version: str = "1.0",
    missing: list[str] | None = None,
    copied: bool = False,
) -> dict[str, Any]:
    run = bundle.get("run", {})
    pack = run.get("pack") or {}
    images = sorted({t["image"] for t in bundle["tasks"]})
    return {
        "name": "METER",
        "version": version,
        "run_id": run.get("id"),
        "seed": run.get("seed"),
        "pack_id": pack.get("id"),
        "generator_sha256": pack.get("generator_sha256"),
        "gate_version": pack.get("gate_version"),
        "pack_sources": pack.get("sources", {}),
        "counts": counts(bundle),
        "images": {"n": len(images), "root": "images" if copied else str(root)},
        "items_file": {
            "path": items_path.name,
            "sha256": sha256_file(items_path),
            "bytes": items_path.stat().st_size,
        },
        "missing_images": missing or [],
        "fields": list(ITEM_FIELDS) + ["image", "image_sha256", "provenance"],
        "answer_types": sorted({t["answer_type"] for t in bundle["tasks"]}),
        "gate": (run.get("eval") or {}).get("shipping_gate"),
        "note": "Same pack_id means the same generator, seed, spec count and gate constants.",
    }


def card(bundle: dict[str, Any], data: dict[str, Any]) -> str:
    c = data["counts"]
    split_rows = "\n".join(f"| {name} | {n} |" for name, n in c["by_split"].items())
    arch_rows = "\n".join(f"| {name} | {n} |" for name, n in c["by_archetype"].items())
    return f"""# METER dataset card

Pack `{data['pack_id']}` (run `{data['run_id']}`, seed {data['seed']}), generator
`{data['generator_sha256']}`, gates `{data['gate_version']}`.

- {c['items']} items on {c['scenes']} scenes, {c['pairs']} base/twin couples, {c['variants']} items in a degraded variant.
- {c['abstain_items']} abstention items, scored as units of two.
- Images: {data['images']['n']} PNGs under `{data['images']['root']}`.

## What an item is
One JSON object per line in `{data['items_file']['path']}`: the question, the
answer the pack asserts, its type and tolerance, the scene the image belongs to,
the twin it is paired with, and the image's relative path and sha256.

## Splits
| split | items |
|---|---|
{split_rows}

## Archetypes
| archetype | items |
|---|---|
{arch_rows}

## Scoring
```
python3 -m worker.grade --bundle <pack> --predictions answers.jsonl --out score.json
```
or, to have METER call the model itself:
```
python3 -m worker.eval.run --provider <name> --model <id> --bundle <pack>
```
Both paths grade with the same function and report the same scene-clustered
interval; twins are the paired panel and never enter the headline.

## Licence
Code MIT (`LICENSE`). Images and generated data CC BY 4.0: cite this pack.
"""


def export(
    pack: Path | str,
    out_dir: Path | str,
    *,
    root: Path | str | None = None,
    version: str = "1.0",
    hashes: bool = True,
) -> dict[str, Any]:
    bundle, bundle_path = loading.load(pack)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = Path(root) if root else loading.pack_root(bundle_path)
    items_path = out / "items.jsonl"
    written = write_items(bundle, base, items_path, hashes=hashes)
    data = manifest(
        bundle,
        items_path=items_path,
        root=base,
        version=version,
        missing=written["missing_images"],
    )
    (out / "manifest.json").write_text(json.dumps(data, indent=1))
    (out / "DATASET_CARD.md").write_text(card(bundle, data))
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description="Export a METER build as a dataset directory.")
    ap.add_argument("--bundle", default=str(loading.SHIPPED), help="pack directory or bundle JSON")
    ap.add_argument("--out", required=True, help="directory to write items.jsonl, manifest and card into")
    ap.add_argument("--images-root", default="", help="directory the bundle's /runs/... paths resolve against")
    ap.add_argument("--version", default="1.0")
    ap.add_argument("--no-hashes", action="store_true", help="skip the per-image sha256 (faster)")
    args = ap.parse_args()

    data = export(
        args.bundle,
        args.out,
        root=args.images_root or None,
        version=args.version,
        hashes=not args.no_hashes,
    )
    c = data["counts"]
    print(
        f"{c['items']} items, {c['scenes']} scenes, {c['pairs']} couples, {data['images']['n']} images "
        f"-> {Path(args.out) / 'items.jsonl'}"
    )
    if data["missing_images"]:
        print(f"  {len(data['missing_images'])} items name an image that is not on disk")
    print(f"  manifest {Path(args.out) / 'manifest.json'} (sha256 {data['items_file']['sha256'][:16]})")


if __name__ == "__main__":
    main()
