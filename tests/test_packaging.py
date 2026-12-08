"""Step 6: the archive never leaks the sealed material, and two builds agree."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_packager():
    spec = importlib.util.spec_from_file_location(
        "packager", ROOT / "scripts" / "package.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["packager"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def manifest(tmp_path_factory):
    packager = load_packager()
    out = tmp_path_factory.mktemp("dist")
    return packager.build(out), out


def test_the_archive_carries_the_bundle_and_its_images(manifest) -> None:
    record, out = manifest
    paths = {f["path"] for f in record["files"]}
    assert "public/data/run.json" in paths
    assert any(p.startswith("public/runs/") and p.endswith(".png") for p in paths)
    assert record["archive"]["sha256"]
    archive = out / record["archive"]["path"]
    assert archive.exists() and archive.stat().st_size > 0


def test_sealed_material_is_never_in_the_archive(manifest) -> None:
    record, _out = manifest
    for item in record["files"]:
        assert not item["path"].startswith("worker/holdout"), item["path"]
        assert not item["path"].startswith("data/audit"), item["path"]
    assert record["excluded"] == ["worker/holdout/**", "data/audit/**"]


def test_the_manifest_names_the_pack_it_came_from(manifest) -> None:
    record, _out = manifest
    bundle = json.loads((ROOT / "public/data/run.json").read_text())
    assert record["pack_id"] == bundle["run"]["pack"]["id"]
    assert record["counts"]["tasks"] == len(bundle["tasks"])
    assert record["counts"]["pairs"] == len(bundle["pairs"])


def test_two_builds_produce_the_same_manifest() -> None:
    packager = load_packager()
    record = packager.check("1.0")
    assert record["pack_id"]
    assert len(record["files"]) > 100


def test_the_card_reports_the_pack_and_its_gate() -> None:
    card = (ROOT / "DATASET_CARD.md").read_text()
    bundle = json.loads((ROOT / "public/data/run.json").read_text())
    assert bundle["run"]["pack"]["id"] in card
    assert "Sealed holdout" in card
    assert "make bench MODEL=" in card


def test_a_stale_case_list_stops_the_build(tmp_path: Path) -> None:
    packager = load_packager()
    bundle = json.loads((ROOT / "public/data/run.json").read_text())
    good = (ROOT / "evals/meter-eval.jsonl").read_text().splitlines()
    stale = tmp_path / "meter-eval.jsonl"
    stale.write_text("\n".join(good[:-1]) + "\n")
    problems = packager.stale_inputs(bundle, stale)
    assert problems and "export_eval" in problems[0]
    assert packager.stale_inputs(bundle, tmp_path / "absent.jsonl")


def test_the_downloads_are_the_files_they_claim_to_be() -> None:
    """The console serves public/downloads; each copy is the source it stands for."""
    copies = (
        ("meter-eval.jsonl", ROOT / "evals/meter-eval.jsonl"),
        ("manifest.json", ROOT / "dist/manifest.json"),
        ("DATASET_CARD.md", ROOT / "DATASET_CARD.md"),
        ("CITATION.cff", ROOT / "CITATION.cff"),
        ("LICENSE", ROOT / "LICENSE"),
    )
    for name, source in copies:
        if not source.exists():
            continue  # dist/ is a build output; the rest are committed with the tree
        published = ROOT / "public" / "downloads" / name
        assert published.exists(), f"public/downloads/{name} is missing: run make downloads"
        assert published.read_bytes() == source.read_bytes(), (
            f"public/downloads/{name} is stale: run make downloads"
        )

    archive = ROOT / "dist" / "meter-1.tar.gz"
    if archive.exists():
        record = json.loads((ROOT / "public/downloads/manifest.json").read_text())
        published = (ROOT / "public" / "downloads" / "manifest.json").read_bytes()
        assert published == (ROOT / "dist" / "manifest.json").read_bytes()
        assert record["archive"]["bytes"] == archive.stat().st_size


def test_the_shipped_case_list_is_accepted() -> None:
    packager = load_packager()
    bundle = json.loads((ROOT / "public/data/run.json").read_text())
    assert packager.stale_inputs(bundle) == []
