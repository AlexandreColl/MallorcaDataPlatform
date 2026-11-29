"""Náyade against its pages recorded on 2026-11-28 for one municipality, Pollença.

The whole island is 53 list pages and two pages per bathing water (some 3 MB), so the fixtures keep the six bathing
waters of Pollença only: a single point (Formentor), several points (Albercuix and Tamarells, three each) and the
restrictions of August 2026 at Tamarells. The tests load the connector with that one municipality, as it was
recorded. Window 2023-01-01..2026-11-27: the four seasons Náyade showed, and the official classification of 2023 and
2024. The two yearly reports (3 and 7 MB) were cut to their pages that mention Pollença, without images or embedded
font programs (the text only needs the ToUnicode maps): 5 KB each.
"""

import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest

from connectors.nayade.classification import (
    Report,
    classification_rows,
    island_section,
    list_reports,
    moved,
    normalize_name,
    point_key,
)
from connectors.nayade.extractor import parse_samples, point_code, title_case, utm_to_latlon
from core.config import load_region
from core.connectors import ConnectorError, registry
from core.connectors.recording import Manifest, RecordedHttp
from core.models import RawPayload, TimeWindow
from core.quality.engine import GapRule, rules_for

FIXTURES = Path(__file__).parent / "fixtures"
POLLENCA = "07042"


def _connector(http=None):
    connector = registry.load("nayade", http=http or RecordedHttp(FIXTURES))
    options = dict(connector.config.options)
    options["municipalities"] = {POLLENCA: options["municipalities"][POLLENCA]}
    connector.config = dataclasses.replace(connector.config, options=options)
    return connector


@pytest.fixture
def recorded():
    """The connector answering from the recordings, with the window and region they were made for."""
    manifest = Manifest.load(FIXTURES)
    return _connector(), manifest.window, load_region(manifest.region)


@pytest.fixture
def observations(recorded):
    connector, window, region = recorded
    return [o for p in connector.extract(window, region) for o in connector.normalize(p, region)]


def _value(observations, entity, metric, day):
    matches = [o.value for o in observations if (o.entity, o.metric) == (entity, metric) and o.ts.date() == day]
    assert matches, (entity, metric, day)
    return matches[0]


def test_one_payload_with_every_bathing_water_of_the_municipality(recorded):
    connector, window, region = recorded

    payloads = connector.extract(window, region)

    assert [p.dataset for p in payloads] == ["bathing_waters", "classification", "classification"]
    zones = json.loads(payloads[0].body)
    assert sorted(z["zone"] for z in zones) == ["1034", "1035", "1036", "1037", "1038", "1039"]
    assert {z["municipality"] for z in zones} == {POLLENCA}
    # bronze keeps the pages from their tabs on: the scripts and menus above them are the same on every page
    assert all(z["samples"].startswith("<table") and "function enviar" not in z["samples"] for z in zones)


def test_every_observation_fits_the_connector_yaml(recorded, observations):
    connector, window, _ = recorded

    for o in observations:
        spec = connector.config.metrics[o.metric]
        assert o.source == "nayade"
        assert o.unit == spec.unit
        assert window.start <= o.ts.date() <= window.end
        assert spec.min <= o.value <= spec.max, o
        assert 39.8 < o.lat < 40.0, o  # Pollença
        assert 2.9 < o.lon < 3.3, o


def test_every_sampling_point_is_an_entity_with_the_name_of_its_bathing_water(recorded):
    connector, window, region = recorded

    payload = connector.extract(window, region)[0]
    names = {e.entity: e.name for e in connector.describe(payload, region)}

    assert len(names) == 10  # six bathing waters, two of them with three points
    assert names["07042_1034_PM1"] == "Playa Formentor"  # one point: the name of the bathing water alone
    assert names["07042_1038_PM2"] == "Playa dels Tamarells (Port de Pollença) (PM2)"
    assert names["07042_1039_PM1"] == "Playa Llenaire (Port de Pollença)"  # "LLENAIRE(PORT DE POLLENÇA)"


def test_samples_of_four_seasons_with_their_results_and_advice(observations):
    seasons = {o.ts.year for o in observations if o.metric == "e_coli"}
    tamarells = "07042_1038_PM1"

    assert seasons == {2023, 2024, 2025, 2026}
    assert _value(observations, tamarells, "e_coli", date(2026, 8, 24)) == 1291
    assert _value(observations, tamarells, "enterococci", date(2026, 8, 24)) == 52
    assert _value(observations, tamarells, "bathing_advice", date(2026, 8, 24)) == 1  # bathing not advised
    assert _value(observations, "07042_1038_PM2", "bathing_advice", date(2026, 8, 24)) == 0  # 86 E. coli: fit


def test_a_restriction_is_its_length_and_level_on_its_opening_day(observations):
    tamarells = "07042_1038_PM1"

    assert _value(observations, tamarells, "incident_days", date(2026, 8, 24)) == 2  # 24 to 26 August
    assert _value(observations, tamarells, "incident_level", date(2026, 8, 24)) == 1


def test_values_are_stamped_on_the_sampling_day_at_local_midnight(observations):
    o = next(o for o in observations if o.entity == "07042_1038_PM1" and o.metric == "e_coli")

    assert o.ts.utcoffset().total_seconds() in {3600, 7200}
    assert (o.ts.hour, o.ts.minute) == (0, 0)


def test_the_window_filters_the_four_seasons(recorded):
    connector, _, region = recorded
    summer = TimeWindow(date(2026, 8, 1), date(2026, 8, 31))

    payload = connector.extract(summer, region)[0]
    days = {o.ts.date() for o in connector.normalize(payload, region)}

    assert days
    assert all(date(2026, 8, 1) <= d <= date(2026, 8, 31) for d in days)


def test_no_gaps_rule_for_the_months_without_samples(recorded):
    connector, window, _ = recorded

    assert connector.config.is_event_source
    assert not any(isinstance(rule, GapRule) for rule in rules_for(connector.config, window))


def test_an_unknown_advice_fails_instead_of_being_dropped(recorded):
    connector, window, region = recorded
    payload = connector.extract(window, region)[0]
    zones = json.loads(payload.body)
    zones[0]["samples"] = zones[0]["samples"].replace("Zona Apta para el ba", "Zona cerrada por obras para el ba", 1)
    changed = RawPayload("nayade", "bathing_waters", window, {}, json.dumps(zones))

    with pytest.raises(ConnectorError, match="unknown advice"):
        list(connector.normalize(changed, region))


def test_a_page_without_its_tabs_fails(recorded):
    _, window, region = recorded

    class Moved:
        def get_text(self, url, params=None, headers=None):
            del params, headers
            return "<a href=\"javascript:verZona('1')\">x</a>" if "Lista" in url else "<html>maintenance</html>"

    with pytest.raises(ConnectorError, match="without its content"):
        _connector(Moved()).extract(window, region)


def test_a_region_without_bathing_waters_fails(recorded):
    _, window, _ = recorded

    class Empty:
        def get_text(self, url, params=None, headers=None):
            del url, params, headers
            return "<html>no zones</html>"

    with pytest.raises(ConnectorError, match="no bathing water"):
        _connector(Empty()).extract(window, load_region("mallorca"))


def test_two_samples_the_same_day_keep_the_worst_value():
    html = """<table><tr><td>Punto Muestreo:</td><td>PLAYA X PM1</td></tr>
    <tr><td>Muestreos:</td></tr>
    <tr><td>02/07/2026</td><td>30 NMP/100 mL</td><td>500 UFC/100 mL</td><td>Zona Apta para el baño</td></tr>
    <tr><td>02/07/2026</td><td>900 NMP/100 mL</td><td>10 NMP/100 mL</td><td>Recomendación de no baño</td></tr>
    </table>"""
    location = """<table class="tituloMenuActivo"><tr><td>Zona Agua Baño:</td><td>PLAYA X</td></tr>
    <tr><td>Denominación:</td><td>PLAYA X PM1</td></tr>
    <tr><td>X:</td><td>500000</td><td>Y:</td><td>4400000</td><td>Huso:</td><td>31</td></tr></table>"""
    connector = _connector()
    body = json.dumps([{"municipality": POLLENCA, "zone": "9", "location": location, "samples": html}])
    window = TimeWindow(date(2026, 7, 1), date(2026, 7, 31))
    payload = RawPayload("nayade", "bathing_waters", window, {}, body)

    values = {o.metric: o.value for o in connector.normalize(payload, load_region("mallorca"))}

    assert parse_samples(html)["PLAYA X PM1"]["samples"][1][1] == "900 NMP/100 mL"
    assert values == {"e_coli": 900, "enterococci": 500, "bathing_advice": 1}


def test_utm_coordinates_of_the_points_become_latitude_and_longitude():
    lat, lon = utm_to_latlon(475293.08, 4376164.44, 31)  # Cala Estància (Palma), checked against the IGN viewer

    assert lat == pytest.approx(39.5348, abs=1e-4)
    assert lon == pytest.approx(2.7125, abs=1e-4)
    assert utm_to_latlon(500000, 0, 31) == pytest.approx((0, 3))  # the origin of zone 31


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("PLAYA DE PALMA", "Playa de Palma"),
        ("PLAYA S'ARENAL", "Playa s'Arenal"),
        ("CALA D'OR", "Cala d'Or"),
        ("PLAYA ES TRENC", "Playa es Trenc"),
    ],
)
def test_names_are_written_as_titles(name, title):
    assert title_case(name) == title


def test_points_without_a_code_are_numbered():
    assert point_code("PLAYA DE PALMA PM3", 1) == "PM3"
    assert point_code("PLAYA DE PALMA", 2) == "PM2"


# --- the official classification ----------------------------------------------------------------------------------


def test_one_classification_payload_per_report_with_its_rows_and_the_pdf_digest(recorded):
    connector, window, region = recorded

    reports = [p for p in connector.extract(window, region) if p.dataset == "classification"]
    bodies = [json.loads(p.body) for p in reports]

    assert [b["season"] for b in bodies] == [2023, 2024]  # 2025 is not published yet
    assert len({p.key for p in reports}) == 2  # one bronze object per report, not one overwriting the other
    assert all(len(b["sha256"]) == 64 for b in bodies)
    assert {row[0] for b in bodies for row in b["rows"]} == {POLLENCA}  # only the rows of the region
    assert len(bodies[1]["rows"]) == 10  # every sampling point of Pollença
    assert bodies[1]["points"]["PLAYADELSTAMARELLSPORTDEPOLLENCAPM1"]["entity"] == "07042_1038_PM1"


def test_the_official_class_lands_on_the_sampling_point_on_31_december(observations):
    official = {(o.entity, o.ts.date()): o for o in observations if o.metric == "official_class"}

    albercuix = official[("07042_1035_PM2", date(2024, 12, 31))]
    assert albercuix.value == 1  # Insuficiente in the report of 2024
    assert official[("07042_1035_PM2", date(2023, 12, 31))].value == 3  # Buena the season before
    assert official[("07042_1034_PM1", date(2024, 12, 31))].value == 4  # Formentor, excellent
    assert albercuix.lat is not None  # matched by name, so it has the point's coordinates
    assert len(official) == 20


def test_a_window_without_the_end_of_a_season_downloads_no_report(recorded):
    connector, _, region = recorded

    payloads = connector.extract(TimeWindow(date(2026, 8, 1), date(2026, 8, 31)), region)

    assert [p.dataset for p in payloads] == ["bathing_waters"]


def test_the_report_list_gives_each_season_its_document_or_link():
    html = """<a class="valorCampo" href="javascript:verDocumento(89)">
                 2024 - INFORME TÉCNICO. Calidad de las aguas de baño en España. Año 2024.</a>
              <a class="valorCampo" href="javascript:verDocumento(87)">2023 - Clasificación de las aguas de baño</a>
              <a class="valorCampo" href="javascript:verEnlace('http://www.msssi.gob.es/x/CABE_2013.pdf');">
                2013 - INFORME TÉCNICO. Calidad de las Aguas de baño en España. Año 2013.</a>"""

    reports = list_reports(html)

    assert reports == [
        Report(2013, None, "http://www.msssi.gob.es/x/CABE_2013.pdf"),
        Report(2023, "87", None),
        Report(2024, "89", None),
    ]
    hosts = {"www.msssi.gob.es": "www.sanidad.gob.es"}
    assert moved(reports[0].url, hosts) == "https://www.sanidad.gob.es/x/CABE_2013.pdf"


def test_rows_survive_a_wrapped_municipality_and_skip_other_islands():
    text = (
        "MUNICIPIO PUNTO DE MUESTREO CLASIFICACIÓN OBSERVACIONES\n"
        "Sant Llorenç des\nCardassar PLAYA SA COMA PM1 Excelente\n"
        "Palma de Mallorca PLAYA DE PALMA PM3  Buena\n"
        "Ciutadella de Menorca PLAYA CALA EN BOSC PM1 Excelente\n"
        "Pollença PLAYA FORMENTOR PM1 Sin Clasificar\n"
    )
    municipalities = {"Sant Llorenç des Cardassar": "07051", "Palma de Mallorca": "07040", "Pollença": "07042"}
    classes = ["Excelente", "Buena", "Suficiente", "Insuficiente", "Sin clasificar"]

    rows = classification_rows(text, municipalities, classes)

    assert rows == [
        ("07051", "PLAYA SA COMA PM1", "Excelente"),
        ("07040", "PLAYA DE PALMA PM3", "Buena"),
        ("07042", "PLAYA FORMENTOR PM1", "Sin Clasificar"),
    ]


def _report(rows, points=None):
    body = {"season": 2016, "url": "x", "sha256": "0" * 64, "rows": rows, "points": points or {}}
    window = TimeWindow(date(2016, 1, 1), date(2016, 12, 31))
    return RawPayload("nayade", "classification", window, {}, json.dumps(body))


def test_a_point_that_no_longer_exists_keeps_its_class_under_an_entity_of_its_own(recorded):
    connector, _, region = recorded
    payload = _report([["07011", "PLAYA DE PALMA NOVA PM1", "Excelente"], ["07011", "PLAYA X PM1", "Sin clasificar"]])

    observations = list(connector.normalize(payload, region))
    names = {e.entity: e.name for e in connector.describe(payload, region)}

    assert [(o.entity, o.value, o.lat) for o in observations] == [("07011_playadepalmanovapm1", 4, None)]
    assert names["07011_playadepalmanovapm1"] == "Playa de Palma Nova PM1"


def test_an_unknown_class_fails_instead_of_being_dropped(recorded):
    connector, _, region = recorded

    with pytest.raises(ConnectorError, match="unknown class"):
        list(connector.normalize(_report([["07011", "PLAYA X PM1", "Cerrada"]]), region))


def test_names_match_without_accents_or_punctuation():
    assert normalize_name("PLAYA D'ALBERCUIX( PORT DE POLLENÇA) PM1") == "PLAYA D ALBERCUIX PORT DE POLLENCA PM1"


def test_only_the_rows_of_the_island_section_count():
    text = (
        "Isla Ibiza\nSant Joan de Labritja PLAYA BENIRRAS PM1 Excelente\n"
        "Isla Mallorca\nPollença PLAYA FORMENTOR PM1 Excelente\n"
        "Isla Menorca\nPollença PLAYA FALSA PM1 Buena\n"
        "Santa Cruz de la\nPalma PLAYA LOS CANCAJOS PM1 Excelente\n"
    )

    section = island_section(text, "Mallorca", ["Menorca", "Ibiza"])

    assert section.strip() == "Pollença PLAYA FORMENTOR PM1 Excelente"
    assert island_section("no heading", "Mallorca", ["Menorca"]) == "no heading"  # the 2016 report has none


def test_a_municipality_of_another_island_that_starts_like_ours_is_dropped():
    text = "Sant Joan de Labritja PLAYA BENIRRAS PM1 Excelente\nSant Joan PLAYA X PM1 Buena\n"

    rows = classification_rows(text, {"Sant Joan": "07049"}, ["Excelente", "Buena"], ["Sant Joan de Labritja"])

    assert rows == [("07049", "PLAYA X PM1", "Buena")]


def test_a_line_break_inside_a_name_still_finds_the_point():
    assert point_key("PLAYA S'ILLOT DE SANT LL ORENÇ PM1") == point_key("PLAYA S'ILLOT DE SANT LLORENÇ PM1")
