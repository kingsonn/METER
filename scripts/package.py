"""Build the distributable pack and its manifest.

The tarball carries what a lab scores on: the bundle, the images it points at,
the licence, the card and the citation. Two things are never in it — the sealed
holdout under worker/holdout and the audit key under data/audit — because a
published pack that leaks either one is no longer a test.

The archive is built with fixed metadata (mtime 0, no owner) so two builds of
the same sources produce the same file hashes, and the manifest records those
hashes next to the pack id.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "public" / "data" / "run.json"
EXCLUDED = ("worker/holdout", "data/audit")
STATIC = (
    "README.md",
    "LICENSE",
    "CITATION.cff",
    "requirements.txt",
    "Makefile",
    "DATASET_CARD.md",
    "evals/meter-eval.jsonl",
    "docs/how-to/factory.md",
    "docs/how-to/score-your-model.md",
    "docs/reference/bundle.md",
)

# The grader travels with the pack: a lab that scores a predictions file needs
# the same parse and the same interval, not a reimplementation of them.
CODE_DIRS = ("worker",)
CODE_SKIP = ("holdout", ".cache", "__pycache__")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


EVAL_CASES = ROOT / "evals" / "meter-eval.jsonl"


def stale_inputs(bundle: dict[str, Any], path: Path = EVAL_CASES) -> list[str]:
    """The shipped case list must be a view of this bundle, case for case."""
    if not path.exists():
        return [f"{path.name} is missing; run python3 scripts/export_eval.py"]
    ids = [json.loads(line)["id"] for line in path.read_text().splitlines() if line.strip()]
    published = [t["id"] for t in bundle["tasks"]]
    if ids != published:
        return [
            f"{path.name} carries {len(ids)} cases, this pack publishes "
            f"{len(published)}; run python3 scripts/export_eval.py"
        ]
    return []


def entries(bundle: dict[str, Any]) -> list[Path]:
    """Every file the archive carries, sorted."""
    paths: list[Path] = []
    for name in STATIC:
        p = ROOT / name
        if p.exists():
            paths.append(p)
    paths.append(BUNDLE)
    for name in CODE_DIRS:
        for path in sorted((ROOT / name).rglob("*.py")):
            if set(path.relative_to(ROOT).parts) & set(CODE_SKIP):
                continue
            paths.append(path)
    for image in sorted({t["image"].lstrip("/") for t in bundle["tasks"]}):
        p = ROOT / "public" / image
        if p.exists():
            paths.append(p)
    return sorted(set(paths))


def _archive(files: list[Path], dest: Path) -> Path:
    tar_path = dest.with_suffix(".tar")
    with tarfile.open(tar_path, "w") as tf:
        for p in files:
            info = tf.gettarinfo(str(p), arcname=str(p.relative_to(ROOT)))
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with p.open("rb") as fh:
                tf.addfile(info, fh)
    if shutil.which("zstd"):
        out = dest.with_suffix(".tar.zst")
        subprocess.run(
            ["zstd", "-19", "-T0", "-q", "-f", "-o", str(out), str(tar_path)],
            check=True,
        )
        tar_path.unlink()
        return out
    out = dest.with_suffix(".tar.gz")
    with tar_path.open("rb") as src, out.open("wb") as raw:
        import gzip

        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
            shutil.copyfileobj(src, gz)
    tar_path.unlink()
    return out


def card(bundle: dict[str, Any], manifest: dict[str, Any]) -> str:
    run = bundle["run"]
    pack = run["pack"]
    counts = manifest["counts"]
    mix = (run.get("mix") or {}).get("declared") or {}
    split_rows = "\n".join(
        f"| {name} | {row['scenes']} | {row['items']} |"
        for name, row in sorted(counts["by_split"].items())
    )
    mix_rows = "\n".join(
        f"| {kind} | {round(share * 100)}% of scenes |" for kind, share in mix.items()
    ) or "| none | — |"
    gate = manifest["gate"]
    return f"""# METER dataset card

Pack `{pack['id']}`, version {manifest['version']}, built {manifest['built_at']}.

## What it measures
Multimodal models reading values off synthetic control-room dashboards: bars,
gauges, thresholds, lamp and alarm counts, line-chart peaks, and compositions
that join two panels. Every item has one answer the oracle can recompute from
the spec, so a wrong answer is a model failure, not a labelling opinion.

## Composition
- {counts['tasks']} published items on {counts['scenes']} scenes.
- {counts['pairs']} minimal-edit couples (a base and its twin).
- {counts['abstain_items']} abstention items, scored as units of two.
- Sealed holdout: {run['holdout']['n_items']} items kept in `{run['holdout']['location']}`, never published.

| split | scenes | items |
|---|---|---|
{split_rows}

## Declared variation
| variation | share |
|---|---|
{mix_rows}

## Scoring
```
make bench MODEL=<model id> PROVIDER=<provider>
```
The harness writes one result file per run under `evals/results/`, a per-call
trace under `evals/traces/`, and books spend in a daily ledger. A run is bound
to one endpoint: a rate limit parks it, it never falls back to another provider.

## Gate
A run ships only if accuracy is at least {gate['min_accuracy']:.2f} and the
text-only baseline is at most {gate['max_text_only_accuracy']:.2f}. The reference
model's position inside the {gate['headroom_band'][0]:.2f}–{gate['headroom_band'][1]:.2f}
band is reported; a cell at or above 0.95 with n ≥ 30 is saturated and blocks the run.

## Licence
Code MIT (`LICENSE`). Images and generated data CC BY 4.0: cite this pack.

## Cite
`CITATION.cff` in this archive.

## Known limits
- Templates and palettes are fixed; a model can learn the layout family.
- Text is rendered at or above the gate floor, so tiny type is not measured.
- Difficulty is empirical from one reference model and labelled provisional.
"""


def build(out_dir: Path, version: str = "1.0") -> dict[str, Any]:
    bundle = json.loads(BUNDLE.read_text())
    run = bundle["run"]
    stale = stale_inputs(bundle)
    if stale:
        raise SystemExit("; ".join(stale))
    out_dir.mkdir(parents=True, exist_ok=True)
    files = entries(bundle)
    for path in files:
        rel = str(path.relative_to(ROOT))
        if rel.startswith(EXCLUDED):
            raise SystemExit(f"refusing to archive {rel}")
    eval_record = run.get("eval") or {}
    gate = eval_record.get("shipping_gate") or {}
    by_split: dict[str, dict[str, int]] = {}
    for task in bundle["tasks"]:
        row = by_split.setdefault(task["split"], {"scenes": 0, "items": 0})
        row["items"] += 1
    for scene in {t["scene_id"] for t in bundle["tasks"]}:
        split = next(t["split"] for t in bundle["tasks"] if t["scene_id"] == scene)
        by_split[split]["scenes"] += 1
    manifest: dict[str, Any] = {
        "name": "METER",
        "version": version,
        "pack_id": run["pack"]["id"],
        "generator_sha256": run["pack"]["generator_sha256"],
        "gate_version": run["pack"]["gate_version"],
        "built_at": run.get("created_at", ""),
        "counts": {
            "tasks": len(bundle["tasks"]),
            "scenes": len({t["scene_id"] for t in bundle["tasks"]}),
            "pairs": len(bundle["pairs"]),
            "abstain_items": run.get("abstain_items", 0),
            "by_split": by_split,
        },
        "gate": {
            "min_accuracy": gate.get("min_accuracy", 0.70),
            "max_text_only_accuracy": gate.get("max_text_only_accuracy", 0.20),
            "headroom_band": gate.get("headroom_band", [0.60, 0.85]),
        },
        "excluded": [f"{p}/**" for p in EXCLUDED],
        "licence": {"code": "MIT", "images": "CC BY 4.0"},
        "files": [
            {"path": str(p.relative_to(ROOT)), "sha256": sha256(p), "bytes": p.stat().st_size}
            for p in files
        ],
    }
    card_path = ROOT / "DATASET_CARD.md"
    card_path.write_text(card(bundle, manifest))
    archive = _archive(files + [card_path], out_dir / f"meter-{version}")
    manifest["archive"] = {
        "path": archive.name,
        "sha256": sha256(archive),
        "bytes": archive.stat().st_size,
        "format": "tar.zst" if archive.suffix == ".zst" else "tar.gz",
    }
    manifest["files"].append(
        {"path": "DATASET_CARD.md", "sha256": sha256(card_path), "bytes": card_path.stat().st_size}
    )
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def _fingerprint(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "pack_id": manifest["pack_id"],
        "counts": manifest["counts"],
        "files": manifest["files"],
        "excluded": manifest["excluded"],
    }


def check(version: str = "1.0") -> dict[str, Any]:
    """Two builds from the same tree must agree file for file."""
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        first = build(Path(a), version)
        second = build(Path(b), version)
    if _fingerprint(first) != _fingerprint(second):
        raise SystemExit("pack manifest is not reproducible: two builds disagree")
    leaked = [
        f["path"]
        for f in first["files"]
        if any(f["path"].startswith(p) for p in EXCLUDED)
    ]
    if leaked:
        raise SystemExit(f"sealed material in the archive: {leaked}")
    return first


def main() -> None:
    ap = argparse.ArgumentParser(description="Package the METER pack.")
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--version", default="1.0")
    ap.add_argument("--check", action="store_true", help="build twice and assert the manifests agree")
    args = ap.parse_args()
    manifest = check(args.version) if args.check else build(args.out, args.version)
    print(
        json.dumps(
            {
                "pack_id": manifest["pack_id"],
                "archive": manifest.get("archive"),
                "files": len(manifest["files"]),
                "counts": manifest["counts"],
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
