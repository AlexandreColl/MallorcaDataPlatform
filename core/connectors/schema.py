"""The JSON Schema of ``connector.yaml``, written from the dataclasses that define it (core/connectors/base.py).

``python -m core.connectors.schema`` (``make contracts``) writes ``connectors/connector.schema.json``. Every
``connector.yaml`` names it on its first line, so an editor with a YAML language server validates and completes the
file as it is written. Tests fail when the committed schema is not the one the dataclasses give, or when a connector
does not validate against it.
``ConnectorConfig.from_yaml`` applies the same keys at load time: an unknown key is an error, not a value ignored.
"""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from core.connectors.base import ConnectorConfig, MetricSpec

SCHEMA = Path(__file__).parent.parent.parent / "connectors" / "connector.schema.json"
# The line every connector.yaml starts with (the scaffold writes it too).
HEADER = "# yaml-language-server: $schema=../connector.schema.json"

Schema = dict[str, Any]

# JSON Schema of each annotation the dataclasses use (they are strings: `from __future__ import annotations`).
TYPES: dict[str, Schema] = {
    "str": {"type": "string"},
    "bool": {"type": "boolean"},
    "int": {"type": "integer"},
    "float | None": {"type": ["number", "null"]},
    "tuple[str, ...]": {"type": "array", "items": {"type": "string"}},
    "Mapping[str, Any]": {"type": "object"},
    "Mapping[str, Mapping[str, Any]]": {"type": "object", "additionalProperties": {"type": "object"}},
    "Mapping[str, MetricSpec]": {"type": "object", "additionalProperties": {"$ref": "#/definitions/metric"}},
}


def _object(cls: type, description: str) -> Schema:
    """A dataclass as a closed object: its keys, typed and described, and no other."""
    properties: dict[str, Schema] = {}
    required: list[str] = []
    for f in fields(cls):
        if not f.metadata.get("yaml", True):
            continue
        if str(f.type) not in TYPES:
            msg = f"{cls.__name__}.{f.name}: no JSON Schema for the annotation {f.type!r}"
            raise TypeError(msg)
        properties[f.name] = {**TYPES[str(f.type)], **f.metadata["schema"], "description": f.metadata["doc"]}
        if f.metadata["required"]:
            required.append(f.name)
    return {
        "type": "object",
        "description": description,
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def schema() -> Schema:
    """The JSON Schema (draft-07, the one editors support best) of ``connector.yaml``."""
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "connector.yaml",
        **_object(ConnectorConfig, "Declarative part of a connector (docs/adding-a-connector.md)."),
        "definitions": {"metric": _object(MetricSpec, "A metric: its dataset, canonical unit and valid range.")},
    }


def render() -> str:
    """The schema as the committed file."""
    return json.dumps(schema(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    SCHEMA.write_text(render(), encoding="utf-8", newline="\n")
