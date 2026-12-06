"""The docs are checkable: links resolve, generated tables are current, pages are listed."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def load(name: str) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"docs_{name}", path)
    assert spec and spec.loader, f"{path} is not importable"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def markdown_files() -> list[Path]:
    return [ROOT / "README.md", *sorted(DOCS.rglob("*.md")), ROOT / "DATASET_CARD.md", ROOT / "PLAN.md"]


def test_every_relative_link_resolves() -> None:
    broken: list[str] = []
    for path in markdown_files():
        if not path.exists():
            continue
        for target in LINK.findall(path.read_text()):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            anchorless = target.split("#", 1)[0]
            if not anchorless:
                continue
            if not (path.parent / anchorless).resolve().exists():
                broken.append(f"{path.relative_to(ROOT).as_posix()} -> {target}")
    assert not broken, "broken relative links:\n  " + "\n  ".join(broken)


def test_the_numbers_in_the_docs_are_the_numbers_in_the_bundle() -> None:
    numbers = load("docs_numbers")
    drift, used = numbers.scan(numbers.load_bundle())
    assert not drift, "stale generated tables (run scripts/docs_numbers.py --write): " + ", ".join(
        f"{path.relative_to(ROOT).as_posix()} [{', '.join(names)}]" for path, names in drift.items()
    )
    assert {"headline", "pack", "mix", "measurement"} <= used, f"documented blocks went missing: {sorted(used)}"


def test_the_cli_reference_is_the_cli() -> None:
    reference = load("docs_reference")
    page = reference.PAGE
    assert page.exists(), "docs/reference/cli.md is missing (run scripts/docs_reference.py --write)"
    assert page.read_text() == reference.render(), "docs/reference/cli.md is stale (run scripts/docs_reference.py --write)"


def test_every_docs_page_is_listed_in_the_index() -> None:
    index = (DOCS / "README.md").read_text()
    missing = [
        page.relative_to(DOCS).as_posix()
        for page in sorted(DOCS.rglob("*.md"))
        if page.name != "README.md" and page.relative_to(DOCS).as_posix() not in index
    ]
    assert not missing, "docs pages missing from docs/README.md: " + ", ".join(missing)
