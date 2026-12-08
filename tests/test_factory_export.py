"""The factory path: a build becomes a dataset, and a file of answers scores like a run.

The property that matters to a lab is that a score produced from a predictions
file is the same measurement as a score produced by METER calling the model. So
the packed-in invariant here is not "the exporter runs": it is that
``report.score`` reproduces the shipped row from the answers alone.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from worker import export as exporter
from worker import grade as grading
from worker.eval import loading

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "public" / "data" / "run.json"


def task(tid: str, scene: str, *, role: str = "base", answer: str = "2", variant: str = "clean") -> dict:
    return {
        "id": tid,
        "scene_id": scene,
        "split": "in-distribution" if variant == "clean" else "variant",
        "archetype": "bar_read",
        "capability": "reading",
        "depth": 1,
        "hops": 0,
        "variant": variant,
        "pair_id": f"p-{scene}",
        "pair_role": role,
        "abstain_condition": None,
        "question": f"what is the value in {scene}?",
        "answer": answer,
        "answer_type": "number",
        "tolerance": 1.0,
        "image": f"/runs/run-t/{scene}.png",
        "provenance": {"source": "spec"},
    }


@pytest.fixture()
def pack(tmp_path: Path) -> Path:
    """A two-scene pack on disk: bundle + runs/, the shape `make factory` writes."""
    runs = tmp_path / "runs" / "run-t"
    runs.mkdir(parents=True)
    for scene in ("s1", "s2"):
        Image.new("RGB", (32, 32), (10, 20, 30)).save(runs / f"{scene}.png")
    tasks = [
        task("s1-a", "s1"),
        task("s1-b", "s1", role="twin", answer="3", variant="annotation-off"),
        task("s2-a", "s2"),
        task("s2-b", "s2", role="twin", answer="5", variant="clean"),
    ]
    bundle = {
        "run": {
            "id": "run-t",
            "seed": 1,
            "pack": {"id": "pk-test", "generator_sha256": "abc", "gate_version": "g1", "sources": {}},
            "eval": {"shipping_gate": {"passed": False, "reason": "no model yet"}},
        },
        "tasks": tasks,
        "pairs": [{"base": "s1-a", "twin": "s1-b"}, {"base": "s2-a", "twin": "s2-b"}],
    }
    (tmp_path / "run.json").write_text(json.dumps(bundle))
    return tmp_path


def test_a_pack_directory_is_found_by_its_bundle(pack: Path) -> None:
    bundle, path = loading.load(pack)
    assert path == pack / "run.json"
    assert loading.bundle_file(pack / "run.json") == pack / "run.json"
    assert loading.pack_root(path) == pack
    assert loading.image_path(bundle["tasks"][0], pack) == pack / "runs" / "run-t" / "s1.png"
    assert not loading.missing_images(bundle["tasks"], pack)


def test_the_shipped_pack_resolves_images_against_public() -> None:
    bundle, path = loading.load()
    root = loading.pack_root(path)
    assert root == ROOT / "public"
    assert not loading.missing_images(bundle["tasks"], root)


def test_export_writes_one_item_per_task_with_a_resolvable_image(pack: Path) -> None:
    data = exporter.export(pack, pack, version="1.0")
    rows = [json.loads(line) for line in (pack / "items.jsonl").read_text().splitlines()]
    bundle, _ = loading.load(pack)
    assert [r["id"] for r in rows] == [t["id"] for t in bundle["tasks"]]
    for row in rows:
        assert (pack / row["image"]).exists()
        assert row["image_sha256"]
        assert row["question"] and row["answer"]
    assert data["counts"] == {
        "items": 4,
        "scenes": 2,
        "pairs": 2,
        "abstain_items": 0,
        "variants": 1,
        "by_split": {"in-distribution": 3, "variant": 1},
        "by_archetype": {"bar_read": 4},
    }
    assert data["images"]["n"] == 2
    assert data["missing_images"] == []


def test_the_manifest_hashes_the_items_file_it_wrote(pack: Path) -> None:
    data = exporter.export(pack, pack)
    assert data["items_file"]["sha256"] == exporter.sha256_file(pack / "items.jsonl")
    assert data["items_file"]["bytes"] == (pack / "items.jsonl").stat().st_size
    assert data["pack_id"] == "pk-test"
    assert "pk-test" in (pack / "DATASET_CARD.md").read_text()


def test_a_clean_variant_is_not_counted_as_a_variant(pack: Path) -> None:
    bundle, _ = loading.load(pack)
    assert exporter.counts(bundle)["variants"] == 1


def test_predictions_are_read_from_all_three_shapes(tmp_path: Path, pack: Path) -> None:
    bundle, _ = loading.load(pack)
    ids = [t["id"] for t in bundle["tasks"]]
    jsonl = tmp_path / "a.jsonl"
    jsonl.write_text("\n".join(json.dumps({"id": i, "answer": "2"}) for i in ids))
    assert grading.read_predictions(jsonl) == {i: ["2"] for i in ids}

    as_list = tmp_path / "b.json"
    as_list.write_text(json.dumps([{"id": ids[0], "answers": ["2", "3"]}]))
    assert grading.read_predictions(as_list) == {ids[0]: ["2", "3"]}

    as_map = tmp_path / "c.json"
    as_map.write_text(json.dumps({"predictions": {ids[0]: "2", ids[1]: ["3"]}}))
    assert grading.read_predictions(as_map) == {ids[0]: ["2"], ids[1]: ["3"]}


def test_a_prediction_without_an_id_or_an_answer_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({"answer": "2"}))
    with pytest.raises(SystemExit):
        grading.read_predictions(bad)
    blank = tmp_path / "blank.jsonl"
    blank.write_text(json.dumps({"id": "x"}))
    with pytest.raises(SystemExit):
        grading.read_predictions(blank)


def test_oracle_answers_score_exactly_one(pack: Path) -> None:
    bundle, _ = loading.load(pack)
    predictions = {t["id"]: [t["answer"]] for t in bundle["tasks"]}
    row = grading.score_file(bundle, predictions, label="oracle")
    assert (row["correct"], row["n"]) == (2, 2)  # twins are the paired panel, not the headline
    assert row["accuracy"] == 1.0
    assert row["unanswered"] == 0


def test_a_wrong_answer_and_an_unanswered_item_are_counted_apart(pack: Path) -> None:
    bundle, _ = loading.load(pack)
    predictions = {"s1-a": ["999"]}
    row = grading.score_file(bundle, predictions, tasks=[t for t in bundle["tasks"] if t["id"] in predictions])
    assert (row["correct"], row["n"]) == (0, 1)
    cover = grading.coverage(bundle, predictions)
    assert (cover["answered"], cover["n_missing"]) == (1, 3)

    skipped = grading.score_file(bundle, {})
    assert skipped["unanswered"] == 4  # every item the file does not answer
    assert skipped["n"] == 0
    assert grading.results_for([], {}) == {}


def test_the_token_parser_is_the_live_parser(pack: Path) -> None:
    """A reply wrapped in prose is parsed the way a live reply would be."""
    bundle, _ = loading.load(pack)
    row = grading.score_file(bundle, {"s1-a": ['{"answer": "2"}']})
    assert row["correct"] == 1


def test_the_shipped_row_recomputes_from_its_answers() -> None:
    """The report a lab reads has to follow from the answers in it, not from the runner."""
    bundle, _ = loading.load()
    eval_record = bundle.get("run", {}).get("eval") or {}
    models = eval_record.get("models") or []
    if not models:
        # A pack nobody has measured is blocked, not passed: if this ever fires,
        # the shipped bundle lost its evaluation and the release gate must say so.
        assert eval_record.get("shipping_gate"), "a pack with no model result must record that it is blocked"
        return
    for recorded in models:
        answers = recorded["answers"]
        predictions = {tid: [row["given"] or ""] for tid, row in answers.items()}
        tasks = [t for t in bundle["tasks"] if t["id"] in answers]
        row = grading.score_file(bundle, predictions, tasks=tasks, label=recorded["label"])
        assert row["correct"] == recorded["correct"]
        assert row["n"] == recorded["n"]
        assert row["accuracy"] == recorded["accuracy"]
        assert (row["ci_low"], row["ci_high"], row["n_scenes"]) == (
            recorded["ci_low"],
            recorded["ci_high"],
            recorded["n_scenes"],
        )
        assert [(c["name"], c["n"], c["correct"]) for c in row["by_capability"]] == [
            (c["name"], c["n"], c["correct"]) for c in recorded["by_capability"]
        ]


def test_the_factory_cli_writes_a_dataset_and_grades_a_file(pack: Path, tmp_path: Path) -> None:
    out = tmp_path / "dataset"
    run = subprocess.run(
        [sys.executable, "-m", "worker.export", "--bundle", str(pack), "--out", str(out)],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    assert (out / "items.jsonl").exists() and (out / "manifest.json").exists()
    answers = tmp_path / "answers.jsonl"
    answers.write_text(
        "\n".join(
            json.dumps({"id": t["id"], "answer": t["answer"]})
            for t in json.loads((pack / "run.json").read_text())["tasks"]
        )
    )
    graded = subprocess.run(
        [
            sys.executable,
            "-m",
            "worker.grade",
            "--bundle",
            str(pack),
            "--predictions",
            str(answers),
            "--out",
            str(tmp_path / "score.json"),
        ],
        capture_output=True,
        text=True,
    )
    assert graded.returncode == 0, graded.stderr
    score = json.loads((tmp_path / "score.json").read_text())
    assert score["accuracy"] == 1.0
    assert score["pack_id"] == "pk-test"
    assert "results" not in score
