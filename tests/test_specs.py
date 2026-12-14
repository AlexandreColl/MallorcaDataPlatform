"""Specs are checked, not just written (specs/README.md, docs/constitution.md principle 11).

Every acceptance criterion of a finished spec has a test that cites it, and every test that cites a criterion names
one that exists. A pytest test cites with ``@pytest.mark.spec("007/C2")``, a dbt test with ``meta: {spec: "007/C2"}``:
a line that mentions ``spec`` and the number of the criterion.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
STATUSES = ("Borrador", "Aceptada", "Hecha", "Descartada")
FILES = ("spec.md", "plan.md", "tasks.md")

_STATUS = re.compile(r"^- \*\*Estado:\*\* *(\w+)", re.MULTILINE)
_CRITERION = re.compile(r"^- \*\*C(\d+)\.\*\* *(.*)$", re.MULTILINE)
_CITATION = re.compile(r"\b(\d{3})/C(\d+)\b")
# Where tests live: the pytest modules, and the YAML and SQL of the dbt tests (not its packages or target).
_TEST_GLOBS = (
    "tests/**/*.py",
    "api/tests/**/*.py",
    "connectors/*/tests/**/*.py",
    "databricks/**/test_*.py",
    "dbt/models/**/*.yml",
    "dbt/snapshots/**/*.yml",
    "dbt/tests/**/*.yml",
    "dbt/tests/**/*.sql",
)


def specs(root: Path) -> dict[str, Path]:
    """The spec folders, by number."""
    return {path.name[:3]: path for path in sorted((root / "specs").glob("[0-9][0-9][0-9]-*")) if path.is_dir()}


def status(spec: Path) -> str:
    """The status a spec declares, or an empty string."""
    found = _STATUS.search((spec / "spec.md").read_text(encoding="utf-8"))
    return found.group(1) if found else ""


def criteria(spec: Path) -> dict[str, bool]:
    """The criteria of a spec (``007/C2``), each with whether it is checked by hand."""
    number = spec.name[:3]
    text = (spec / "spec.md").read_text(encoding="utf-8")
    return {f"{number}/C{n}": rest.startswith("(manual)") for n, rest in _CRITERION.findall(text)}


def citations(root: Path) -> dict[str, list[str]]:
    """The criteria the tests cite, with the files that cite each one. This module is left out: it quotes examples."""
    cited: dict[str, list[str]] = {}
    paths = {p for pattern in _TEST_GLOBS for p in root.glob(pattern)} - {Path(__file__)}
    for path in sorted(paths):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "spec" in line:
                for number, n in _CITATION.findall(line):
                    cited.setdefault(f"{number}/C{n}", []).append(str(path.relative_to(root)))
    return cited


def untested(root: Path) -> list[str]:
    """Criteria of finished specs, not checked by hand, that no test cites."""
    cited = citations(root)
    return [
        criterion
        for spec in specs(root).values()
        if status(spec) == "Hecha"
        for criterion, manual in criteria(spec).items()
        if not manual and criterion not in cited
    ]


def unknown(root: Path) -> list[str]:
    """Citations of criteria that no spec has."""
    known = {criterion for spec in specs(root).values() for criterion in criteria(spec)}
    return [
        f"{criterion} in {', '.join(files)}" for criterion, files in citations(root).items() if criterion not in known
    ]


def test_every_criterion_of_a_finished_spec_has_a_test():
    assert untested(ROOT) == []


def test_every_cited_criterion_exists():
    assert unknown(ROOT) == []


@pytest.mark.parametrize("spec", list(specs(ROOT).values()), ids=lambda spec: spec.name)
def test_every_spec_has_its_three_files_and_a_status(spec):
    assert [name for name in FILES if not (spec / name).is_file()] == []
    assert status(spec) in STATUSES
    assert criteria(spec)


def test_the_template_has_the_three_files_and_starts_as_a_draft():
    template = ROOT / "specs" / "_template"
    assert [name for name in FILES if not (template / name).is_file()] == []
    assert status(template) == "Borrador"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


SPEC = """\
# 007 · Moved stations

- **Estado:** Hecha

## Criterios de aceptación

- **C1.** A moved station keeps its history.
- **C2.** (manual) The README says so.
- **C3.** Its new position is the current one.
"""


@pytest.fixture
def repo(tmp_path):
    _write(tmp_path / "specs" / "007-moved-stations" / "spec.md", SPEC)
    _write(tmp_path / "tests" / "test_moved.py", '@pytest.mark.spec("007/C1")\ndef test_a(): ...\n')
    _write(tmp_path / "dbt" / "models" / "_core.yml", '      - unique:\n          config: {meta: {spec: "007/C3"}}\n')
    return tmp_path


def test_criteria_cited_by_pytest_and_dbt_tests_are_tested(repo):
    assert criteria(repo / "specs" / "007-moved-stations") == {"007/C1": False, "007/C2": True, "007/C3": False}
    assert untested(repo) == []
    assert unknown(repo) == []


def test_a_criterion_without_a_test_is_reported_once_the_spec_is_finished(repo):
    _write(repo / "dbt" / "models" / "_core.yml", "      - unique\n")
    assert untested(repo) == ["007/C3"]
    _write(repo / "specs" / "007-moved-stations" / "spec.md", SPEC.replace("Hecha", "Aceptada"))
    assert untested(repo) == []


def test_a_test_of_a_dbt_snapshot_cites_too(repo):
    _write(repo / "dbt" / "models" / "_core.yml", "      - unique\n")
    _write(
        repo / "dbt" / "snapshots" / "snap_stations.yml",
        '      - unique:\n          config: {meta: {spec: "007/C3"}}\n',
    )
    assert untested(repo) == []


def test_a_citation_of_a_criterion_that_does_not_exist_is_reported(repo):
    _write(repo / "tests" / "test_other.py", '@pytest.mark.spec("007/C9")\ndef test_b(): ...\n')
    assert unknown(repo) == ["007/C9 in tests/test_other.py"]


def test_a_number_on_a_line_without_spec_is_not_a_citation(repo):
    _write(repo / "tests" / "test_other.py", 'URL = "https://example.org/123/C4"\n')
    assert unknown(repo) == []
