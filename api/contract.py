"""The contract of the API: its OpenAPI document, committed as ``api/openapi.json``.

``python -m api.contract`` writes it from the app (``make contracts``, which then writes the web's types from it,
api/typescript.py). A test fails when the committed document is not what the API serves, so a change to a route or a
response model reaches the pull request as a diff of the contract, where a reviewer reads it. CI compares that diff
with the base branch and fails on a breaking change that the title does not declare (oasdiff, docs/git-workflow.md).

FastAPI writes the document from the code, so the code is still where a change is made; what the contract adds is
that no change to the interface goes unseen, and that the web and any other client build on a versioned file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from api.main import create_app
from api.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Iterator

CONTRACT = Path(__file__).parent / "openapi.json"


class _NoDatabase:
    """The database of an app built only to read its OpenAPI document: no query ever runs."""

    def fetch_all(self, sql: str, params: object = None) -> list[dict[str, Any]]:  # noqa: ARG002 - the protocol
        msg = "no database: the app is built only for its schema"
        raise RuntimeError(msg)

    def stream(self, sql: str, params: object = None) -> Iterator[dict[str, Any]]:  # noqa: ARG002 - the protocol
        msg = "no database: the app is built only for its schema"
        raise RuntimeError(msg)

    def ping(self) -> bool:
        return False


def document() -> dict[str, Any]:
    """The OpenAPI document the API serves at ``/openapi.json``."""
    return create_app(Settings(), database=_NoDatabase()).openapi()


def render() -> str:
    """The document as the committed file: indented, in the order FastAPI writes it, non-ASCII kept."""
    return json.dumps(document(), indent=2, ensure_ascii=False) + "\n"


def committed() -> dict[str, Any]:
    """The committed contract."""
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    CONTRACT.write_text(render(), encoding="utf-8", newline="\n")
