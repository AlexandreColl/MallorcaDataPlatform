"""connector.yaml has one definition: the dataclasses of core/connectors/base.py, which give its JSON Schema and the
keys ``from_yaml`` accepts."""

import jsonschema
import pytest
import yaml

from core.connectors import schema
from core.connectors.base import ConnectorConfig, ConnectorError
from core.connectors.scaffold import CONNECTOR_YAML

CONNECTOR_YAMLS = sorted(schema.SCHEMA.parent.glob("*/connector.yaml"))


def test_the_committed_schema_is_the_one_the_dataclasses_give():
    # Out of date: run `make contracts` and commit connectors/connector.schema.json.
    assert schema.SCHEMA.read_text(encoding="utf-8") == schema.render()


def test_the_schema_is_valid_draft_7():
    jsonschema.Draft7Validator.check_schema(schema.schema())


@pytest.mark.parametrize("path", CONNECTOR_YAMLS, ids=lambda path: path.parent.name)
def test_every_connector_names_the_schema_and_validates_against_it(path):
    text = path.read_text(encoding="utf-8")
    assert text.splitlines()[0] == schema.HEADER
    jsonschema.Draft7Validator(schema.schema()).validate(yaml.safe_load(text))


def test_a_new_connector_starts_valid():
    text = CONNECTOR_YAML.format(name="demo", title="Demo", cls="DemoConnector")
    assert text.splitlines()[0] == schema.HEADER
    jsonschema.Draft7Validator(schema.schema()).validate(yaml.safe_load(text))


def _write(tmp_path, body):
    folder = tmp_path / "demo"
    folder.mkdir()
    path = folder / "connector.yaml"
    path.write_text("name: demo\nentrypoint: connectors.demo.extractor:Demo\n" + body, encoding="utf-8")
    return path


def test_a_misspelt_key_is_an_error_that_names_the_right_one(tmp_path):
    # It used to be ignored: the connector ran with lag_days 0 and asked for days not yet published.
    path = _write(tmp_path, "lag_day: 3\n")
    with pytest.raises(ConnectorError, match=r"unknown key 'lag_day' \(did you mean 'lag_days'\?\)"):
        ConnectorConfig.from_yaml(path)
    assert not jsonschema.Draft7Validator(schema.schema()).is_valid(yaml.safe_load(path.read_text(encoding="utf-8")))


def test_an_unknown_key_of_a_metric_is_an_error(tmp_path):
    path = _write(tmp_path, "datasets: {main: {}}\nmetrics:\n  rain: {dataset: main, unit: mm, maximum: 500}\n")
    with pytest.raises(ConnectorError, match=r"metric 'rain': unknown key 'maximum'"):
        ConnectorConfig.from_yaml(path)


def test_a_file_that_is_not_a_mapping_is_an_error(tmp_path):
    path = tmp_path / "demo" / "connector.yaml"
    path.parent.mkdir()
    path.write_text("- name: demo\n", encoding="utf-8")
    with pytest.raises(ConnectorError, match="expected a mapping of keys, got list"):
        ConnectorConfig.from_yaml(path)


def test_the_schema_describes_every_key():
    keys = schema.schema()["properties"] | schema.schema()["definitions"]["metric"]["properties"]
    assert all(prop["description"] for prop in keys.values())
    assert schema.schema()["required"] == ["name", "entrypoint"]
