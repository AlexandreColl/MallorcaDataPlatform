"""Versions written in more than one place are the same in all of them."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _requirements(path: Path) -> dict[str, str]:
    pins = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        requirement = line.split("#", 1)[0].strip()
        if "==" in requirement:
            name, version = requirement.split("==", 1)
            pins[name.strip().lower()] = version.strip()
    return pins


def _dockerfile_arg(name: str) -> str:
    text = (ROOT / "docker" / "airflow" / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(rf"^ARG {name}=(\S+)$", text, re.MULTILINE)
    assert match, f"{name} not found in the Dockerfile"
    return match.group(1)


def test_ci_dbt_matches_the_image():
    pins = _requirements(ROOT / "requirements" / "dbt.txt")
    assert pins["dbt-core"] == _dockerfile_arg("DBT_CORE_VERSION")
    assert pins["dbt-postgres"] == _dockerfile_arg("DBT_POSTGRES_VERSION")


def test_the_lint_and_test_tools_are_pinned_once():
    # CI and the dev image read their versions from requirements/dev.txt; pre-commit can only repeat the one of ruff.
    pins = _requirements(ROOT / "requirements" / "dev.txt")
    hooks = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))["repos"]
    (ruff,) = [repo["rev"] for repo in hooks if repo["repo"].endswith("/ruff-pre-commit")]
    assert ruff == f"v{pins['ruff']}"
    for path in (".github/workflows/ci.yml", "docker/airflow/Dockerfile"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert not re.search(r"\b(ruff|pytest|httpx2)==\d", text), f"{path} repeats a version of requirements/dev.txt"


def test_ci_tflint_matches_the_makefile():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    image = re.search(r"ghcr\.io/terraform-linters/tflint:\S+", makefile)
    assert image
    assert image.group(0) in workflow
