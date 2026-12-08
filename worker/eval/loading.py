"""Find a pack's bundle and the files its image paths point at.

A pack is a directory: ``run.json`` (the bundle) beside ``runs/<run_id>/``
holding the images its tasks name. The shipped pack is ``public/`` used that
way, and ``worker.export`` writes the same shape for a fresh build, so one
resolver serves the repo's own bundle, a built tarball and a lab's own run.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "public"
SHIPPED = PUBLIC / "data" / "run.json"

BUNDLE_NAMES = ("run.json", "bundle.json")


def pack_root(bundle_path: Path) -> Path:
    """The directory a task's ``/runs/...`` path is relative to.

    ``public/data/run.json`` resolves against ``public/``; any other bundle
    resolves against the directory that holds it, which is what ``worker.export``
    writes beside ``run.json`` and ``runs/``.
    """
    bundle_path = Path(bundle_path).resolve()
    if bundle_path.parent.name == "data" and (bundle_path.parent.parent / "runs").exists():
        return bundle_path.parent.parent
    return bundle_path.parent


def bundle_file(pack: Path | str) -> Path:
    """Accept a pack directory or the bundle file itself."""
    path = Path(pack)
    if path.is_dir():
        for name in BUNDLE_NAMES:
            if (path / name).exists():
                return path / name
        raise SystemExit(f"no {' or '.join(BUNDLE_NAMES)} in {path}")
    if not path.exists():
        raise SystemExit(f"no bundle at {path}")
    return path


def load(pack: Path | str = SHIPPED) -> tuple[dict[str, Any], Path]:
    path = bundle_file(pack)
    return json.loads(path.read_text()), path


def image_path(task: dict[str, Any], root: Path = PUBLIC) -> Path:
    """The file behind a task's image.

    A public task carries a site path (``/runs/run-08/8000.png``) that means
    ``<root>`` + that path; the sealed holdout carries a real absolute path.
    Only an on-disk absolute path is taken as a file, so a site path is never
    read as ``/runs/...`` and silently sent as a text-only prompt.
    """
    location = Path(task["image"])
    if location.is_absolute() and location.exists():
        return location
    return Path(root) / str(task["image"]).lstrip("/")


def missing_images(tasks: list[dict[str, Any]], root: Path) -> list[str]:
    return [t["id"] for t in tasks if not image_path(t, root).exists()]
