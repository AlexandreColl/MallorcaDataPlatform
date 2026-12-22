"""dbt's layers only read downwards: staging reads sources, intermediate models read staging, seeds and each other.

An intermediate model that read a mart would invert the layers, and a view on a table dbt rebuilds would vanish with
it: dbt swaps a rebuilt table in and drops the old one with CASCADE, which takes the views that read it along. So an
intermediate model that reads another one materialised as a table is a table itself. Seeds are reloaded in place
(truncated, not dropped), so views may read them.
"""

import re
from pathlib import Path

DBT = Path(__file__).parent.parent / "dbt"
REF = re.compile(r"ref\('(\w+)'\)")
TABLE = re.compile(r"config\(materialized='table'\)")


def _models(layer: str) -> dict[str, str]:
    return {path.stem: path.read_text(encoding="utf-8") for path in (DBT / "models" / layer).rglob("*.sql")}


STAGING = _models("staging")
INTERMEDIATE = _models("intermediate")
SEEDS = {path.stem for path in (DBT / "seeds").glob("*.csv")}


def test_staging_reads_only_sources():
    assert {name: REF.findall(sql) for name, sql in STAGING.items() if REF.findall(sql)} == {}


def test_intermediate_models_read_only_the_layers_below_them():
    below = set(STAGING) | set(INTERMEDIATE) | SEEDS
    reads_above = {name: sorted(set(REF.findall(sql)) - below) for name, sql in INTERMEDIATE.items()}
    assert {name: refs for name, refs in reads_above.items() if refs} == {}


def test_an_intermediate_model_that_reads_a_table_is_a_table():
    tables = {name for name, sql in INTERMEDIATE.items() if TABLE.search(sql)}
    views_on_tables = {
        name: sorted(set(REF.findall(sql)) & tables) for name, sql in INTERMEDIATE.items() if name not in tables
    }
    assert {name: refs for name, refs in views_on_tables.items() if refs} == {}
