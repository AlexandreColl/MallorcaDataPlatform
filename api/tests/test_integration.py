"""Every endpoint against a real warehouse with the dbt marts: the SQL runs and the rows fit the response models.

Runs only with ``API_INTEGRATION=1`` (CI runs it after ``dbt build`` on the empty warehouse; locally it can point
at the stack's warehouse). Connection settings come from WAREHOUSE_* and API_DB_* as in the API itself.
"""

import os

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import Settings

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("API_INTEGRATION") != "1", reason="needs API_INTEGRATION=1 and a warehouse"),
]


@pytest.fixture(scope="module")
def api():
    with TestClient(create_app(Settings.from_env())) as client:  # the context manager opens the pool
        yield client


def test_health(api):
    assert api.get("/v1/health").json()["database"] == "ok"


@pytest.mark.parametrize(
    "path",
    [
        "/v1/sources",
        "/v1/locations",
        "/v1/water/reserves",
        "/v1/water/aquifers",
        "/v1/climate/monthly",
        "/v1/tourism/monthly",
        "/v1/resources/monthly",
        "/v1/anomalies?start=2016-01-01T00:00:00Z&limit=5",
        "/v1/corrections?start=2016-01-01T00:00:00Z&limit=5",
        "/v1/mobility/daily?from=2016-01-01",
        "/v1/mobility/stops",
        "/v1/mobility/routes",
        "/v1/mobility/bike-stations",
        "/v1/mobility/bikes/hourly?from=2026-11-01",
        "/v1/series?source=aemet",
        "/v1/series/daily?source=aemet&entity=B228&metric=temperature_2m_mean",
        "/v1/weather/daily?from=2016-01-01",
        "/v1/weather/episodes?from=2016-01-01",
        "/v1/weather/model-bias",
        "/v1/weather/stations",
        "/v1/weather/stations?source=socib",
        "/v1/weather/stations?date=2026-10-01",
        "/v1/warnings?start=2016-01-01T00:00:00Z",
        "/v1/warnings/zones",
        "/v1/population?from=2020",
        "/v1/tourism/dwellings?from=2024-01-01",
        "/v1/water/bathing",
        "/v1/water/bathing/island",
        "/v1/unemployment/monthly?from=2006-01-01",
        "/v1/unemployment/municipalities",
        "/v1/unemployment/seasonality",
        "/v1/population/pressure?from=1997-01-01",
        "/v1/municipalities",
        "/v1/air-quality/latest",
        "/v1/air-quality/pollen-dust?from=2018-01-01",
        "/v1/air-quality/dust-episodes?from=2018-01-01",
        "/v1/air-quality/dust-pm10",
        "/v1/sea/hourly?start=2016-01-01T00:00:00Z",
        "/v1/sea/model-bias",
        "/v1/sea/temperature/daily?from=2016-01-01",
        "/v1/sea/temperature/monthly",
        "/v1/sea/temperature/model-bias",
        "/v1/sea/heatwaves?from=1981-09-01",
        "/v1/electricity/daily?from=2015-01-01",
        "/v1/earthquakes",
        "/v1/quality/rules",
        "/v1/anomalies/daily?start=2016-01-01T00:00:00Z",
        "/v1/anomalies/benchmark",
    ],
)
def test_every_endpoint_runs_its_sql(api, path):
    response = api.get(path)

    assert response.status_code == 200, response.text


def test_every_source_has_its_governance_and_sla(api):
    sources = api.get("/v1/sources").json()

    assert len(sources) >= 15  # the seed, even on an empty warehouse
    for source in sources:
        assert source["governance"]["owner"], source["source"]
        assert source["governance"]["terms_url"].startswith("https://"), source["source"]
        if source["governance"]["lifecycle"] == "history":
            assert source["sla"]["data_age_hours"] is None, source["source"]


def test_observations_of_every_source(api):
    for source in api.get("/v1/sources").json():
        response = api.get("/v1/observations", params={"source": source["source"], "limit": 3})
        assert response.status_code == 200, response.text
        assert len(response.json()["items"]) <= 3


def test_the_role_cannot_write(api):
    db = api.app.state.warehouse.db
    with pytest.raises(Exception, match=r"read-only|permission denied"):
        db.fetch_all("DELETE FROM gold.dim_sources")


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
def test_export_reads_through_a_server_side_cursor(api, fmt):
    params = {"source": "aemet", "start": "2016-01-01T00:00:00Z", "end": "2017-01-01T00:00:00Z", "format": fmt}
    response = api.get("/v1/observations/export", params=params)

    assert response.status_code == 200, response.text
    assert int(response.headers["x-total-count"]) >= 0
    if fmt == "csv":
        assert response.text.splitlines()[0] == "source,entity,metric,ts,value,unit,quality,lat,lon"
        assert len(response.text.splitlines()) == int(response.headers["x-total-count"]) + 1
