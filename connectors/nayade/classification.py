"""The official classification of the bathing waters, from the yearly reports of the Ministerio de Sanidad.

Náyade lists the reports under "Informes técnicos" (``verCategoriaCiudadanoAction.do?codCategoria=3``): one per
season, each a ``verDocumento(<id>)`` link (a zip with the PDF, from ``ciudadanoDownloadAction.do``) or, for 2013, a
``verEnlace('<url>')`` to the old ministry site. Since 2012 every report has a table per island with the municipality,
the sampling point and its class under Directive 2006/7/EC ("Excelente", "Buena", "Suficiente", "Insuficiente", or
"Sin clasificar"), so the class is per sampling point and its name is the same as in Náyade's own pages.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

# A report of the list: the link (a document id or a URL) and the season in front of its title ("2024 - INFORME...").
_REPORT = re.compile(
    r"""(?:verDocumento\((?P<id>\d+)\)|verEnlace\('(?P<url>[^']+)'\))[^>]*>\s*(?P<season>(?:19|20)\d{2})\s*-""",
)


@dataclass(frozen=True)
class Report:
    """One yearly report of the list: its season and where to download it."""

    season: int
    document_id: str | None = None
    url: str | None = None


def normalize_name(text: str) -> str:
    """Upper case without accents or punctuation, single spaces: the key that matches a point across the sources."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", plain).split())


def list_reports(html: str) -> list[Report]:
    """The reports of the list page, one per season (the first link of a season wins), oldest first."""
    reports: dict[int, Report] = {}
    for match in _REPORT.finditer(html):
        season = int(match["season"])
        reports.setdefault(season, Report(season, match["id"], match["url"]))
    return [reports[s] for s in sorted(reports)]


def moved(url: str, hosts: Mapping[str, str]) -> str:
    """The URL on the host the ministry moved it to (www.msssi.gob.es is now www.sanidad.gob.es), over https."""
    parts = urlsplit(url)
    host = hosts.get(parts.netloc)
    return urlunsplit(("https", host, *parts[2:])) if host else url


def pdf_bytes(body: bytes) -> bytes:
    """The PDF of a download: Náyade zips its documents, the old ministry site serves them as they are."""
    if body.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            name = next((n for n in archive.namelist() if n.lower().endswith(".pdf")), None)
            if name is None:
                msg = f"a report zip without a PDF: {archive.namelist()}"
                raise ValueError(msg)
            return archive.read(name)
    return body


def pdf_text(document: bytes) -> str:
    """The text of every page of a PDF, one page after the other."""
    from pypdf import PdfReader  # noqa: PLC0415 - only the classification runs need it

    # pypdf warns about every font it cannot fully parse (fontTools is not installed): noise, the text is fine.
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(document)).pages)


def digest(document: bytes) -> str:
    """SHA-256 of the PDF, kept in bronze with the rows taken from it."""
    return hashlib.sha256(document).hexdigest()


def island_section(text: str, island: str, others: Iterable[str]) -> str:
    """The part of a report from the island's heading to the next island's, or the whole text without a heading.

    The heading is a line with the island's name alone ("Isla Mallorca" since 2017, "Mallorca" or "MALLORCA" before;
    the 2016 report has none). The section ends at the heading of any of ``others`` (Menorca follows Mallorca).
    """
    heading = re.compile(rf"(?im)^[ \t]*(?:isla[ \t]+)?{re.escape(island)}[ \t]*$")
    start = heading.search(text)
    if start is None:
        return text
    ends = [
        m.start()
        for other in others
        if (m := re.compile(rf"(?im)^[ \t]*(?:isla[ \t]+)?{re.escape(other)}[ \t]*$").search(text, start.end()))
    ]
    return text[start.end() : min(ends, default=len(text))]


def classification_rows(
    text: str, municipalities: Mapping[str, str], classes: Iterable[str], ignored: Iterable[str] = ()
) -> list[tuple[str, str, str]]:
    """(INE code, sampling point, class) of every row of the text whose municipality is one of ``municipalities``.

    ``municipalities`` maps the names the report uses (Náyade's: "Palma de Mallorca", "Pobla (Sa)") to INE codes. A
    long municipality name may wrap onto the next line of the table, so any run of white space separates its words.
    ``ignored`` are municipalities of other places whose name starts like one of ours ("Sant Joan de Labritja", in
    Ibiza, and "Sant Joan"): they take part in the match, longest name first, and their rows are dropped.
    """
    names = sorted({*municipalities, *ignored}, key=len, reverse=True)
    alternation = "|".join(r"\s+".join(re.escape(word) for word in name.split()) for name in names)
    known = "|".join(re.escape(c) for c in sorted(classes, key=len, reverse=True))
    row = re.compile(
        rf"(?:^|\n)[ \t]*(?P<muni>{alternation})\s+(?P<point>[^\n]*?\bPM\s*\d+)\s+(?P<cls>{known})[ \t]*(?=\n|$)",
        re.IGNORECASE,
    )
    by_key = {normalize_name(name): code for name, code in municipalities.items()}
    rows = []
    for match in row.finditer(text):
        code = by_key.get(normalize_name(match["muni"]))
        if code is not None:
            rows.append((code, " ".join(match["point"].split()), match["cls"].strip()))
    return rows


def point_key(name: str) -> str:
    """The key a point is matched and named by: its normalized name without spaces.

    A line break inside a word of the 2012 report ("SANT LL ORENÇ") then matches the point all the same.
    """
    return normalize_name(name).replace(" ", "")
