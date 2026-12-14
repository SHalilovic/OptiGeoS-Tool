# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the offline list of towns and postal codes of the place search (batch T3).

The Project location window searches with Nominatim (online).  While the user types, and
when that service cannot be reached, it uses an offline list of the populated places and
postal codes of Germany, Austria and Switzerland (:mod:`gui.core.places`).  This script
makes that list from the GeoNames exports (https://www.geonames.org, CC BY 4.0):

* ``export/dump/{DE,AT,CH}.zip`` (places and the states / cantons),
* ``export/dump/alternatenames/{DE,AT,CH}.zip`` (names in other languages),
* ``export/zip/{DE,AT,CH}.zip`` (postal codes).

It writes ``data/places/places_dach.tsv.gz``, ``data/places/postal_dach.tsv.gz`` (format
version 1, below) and ``data/places/NOTICE.txt`` (source, date, licence and the changes
made).  Only data is downloaded; nothing downloaded is executed.

    python scripts/build_places.py [--work DIR] [--out DIR] [--user-agent TEXT]

``--work`` keeps the downloaded archives in ``DIR`` (default: a temporary folder that is
removed); an archive already there is used again (delete it to download it anew).
``--out`` writes the three files elsewhere (default ``data/places``).

Rules:

* Places: feature class P without PPLH, PPLQ, PPLW and PPLCH (historical, abandoned,
  destroyed, religious centres).
* Alternate names: the languages "" (none given), de, en, fr, it, rm, gsw, bar and abbr;
  not historic, not colloquial, Latin script only, at most 60 characters, without digits
  (abbreviations may have digits).
* Shown name: the preferred German name, else the first German name, else the GeoNames
  name.  English name: the same with ``en``, kept only when it is not the German name or
  a shortening of it ("Munich", "Vienna"; not "Garching" for "Garching bei München").
* Search keys: every name above folded (:func:`fold`), also with ä/ö/ü written ae/oe/ue.
* Region: the name of the first-order division (ADM1; for the postal codes the state the
  postal list gives); the German states that GeoNames names in English get their German
  names.
* Postal codes: the rows with latitude and longitude, each (code, place) once; a row
  without a position accuracy (mostly codes of large customers and post office boxes)
  only when its place is a place of the list, or two of them ("Stuttgart Sonnenberg").

File format 1 (UTF-8, LF, gzip with mtime 0, so equal input gives equal bytes):

* ``places_dach.tsv.gz``: header ``#OptiGeoS places 1<TAB>GeoNames (CC BY 4.0)
  https://www.geonames.org<TAB>DE AT CH<TAB><date of the data>``; rows sorted by
  population (descending), then name: ``name_de, name_en (or ""), keys ("|"-joined,
  sorted), lat, lon (5 decimals), country, region, population, feature_code``.
* ``postal_dach.tsv.gz``: header ``#OptiGeoS postal codes 1<TAB>GeoNames (CC BY 4.0)
  https://www.geonames.org<TAB>DE AT CH<TAB><date>``; rows sorted by country, code and
  place: ``country, code, place, region, lat, lon (4 decimals)``.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import email.utils
import gzip
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unicodedata
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "places")
BASE_URL = "https://download.geonames.org/export"
USER_AGENT = "OptiGeoS-BHE-Planning-Tool/1.0 (place list build script)"
TIMEOUT_S = 120
COUNTRIES = ("DE", "AT", "CH")
#: the archives: (folder in the work folder, URL folder)
SOURCES = (("dump", "dump"), ("alternatenames", "dump/alternatenames"), ("zip", "zip"))
SOURCE_TEXT = "GeoNames (CC BY 4.0) https://www.geonames.org"
PLACES_HEADER = "#OptiGeoS places 1"
POSTAL_HEADER = "#OptiGeoS postal codes 1"

SKIP_CODES = frozenset({"PPLH", "PPLQ", "PPLW", "PPLCH"})
KEY_LANGUAGES = frozenset({"", "de", "en", "fr", "it", "rm", "gsw", "bar", "abbr"})
MAX_NAME = 60
#: GeoNames names these German states in English; the list shows the German names
DE_STATES = {
    "Bavaria": "Bayern",
    "Lower Saxony": "Niedersachsen",
    "Saxony": "Sachsen",
    "Saxony-Anhalt": "Sachsen-Anhalt",
    "Thuringia": "Thüringen",
    "Mecklenburg-Western Pomerania": "Mecklenburg-Vorpommern",
    "Free and Hanseatic City of Hamburg": "Hamburg",
    "Land Berlin": "Berlin",
}
_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


def fold(text) -> str:
    """The search form of a name (the same as :func:`gui.core.places.fold`): ß → ss,
    accents removed, case folded, every other character than a letter or digit a space."""
    text = str(text).replace("ß", "ss").replace("ẞ", "ss")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def keys_of(name) -> set:
    """The search keys of one name: folded, and folded with ä/ö/ü as ae/oe/ue."""
    return {fold(name), fold(str(name).translate(_TRANSLIT))} - {""}


def latin(text) -> bool:
    """True when every letter of ``text`` is a Latin letter."""
    for char in text:
        if char.isalpha():
            try:
                if "LATIN" not in unicodedata.name(char):
                    return False
            except ValueError:
                return False
    return True


# ---------------------------------------------------------------------------
# download
# ---------------------------------------------------------------------------
def _download(url: str, target: str, user_agent: str) -> str:
    """Download ``url`` to ``target``; the server's Last-Modified date (ISO) or ""."""
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:
        data = reply.read()
        modified = reply.headers.get("Last-Modified") or ""
    part = target + ".part"
    with open(part, "wb") as handle:
        handle.write(data)
    os.replace(part, target)
    print(f"downloaded {url} ({len(data) / 1e6:.2f} MB, {time.perf_counter() - started:.1f} s)")
    try:
        return email.utils.parsedate_to_datetime(modified).date().isoformat()
    except (TypeError, ValueError):
        return ""


def fetch(work: str, user_agent: str = USER_AGENT) -> dict:
    """The nine archives in ``work`` (downloaded unless there already); their data dates
    ``{"dump/DE.zip": "2026-11-25", …}`` (the server's Last-Modified, else the file date)."""
    record = os.path.join(work, "last_modified.json")
    try:
        with open(record, encoding="utf-8") as handle:
            dates = json.load(handle)
    except (OSError, ValueError):
        dates = {}
    for folder, url_folder in SOURCES:
        os.makedirs(os.path.join(work, folder), exist_ok=True)
        for country in COUNTRIES:
            name = f"{folder}/{country}.zip"
            target = os.path.join(work, folder, f"{country}.zip")
            if os.path.isfile(target):
                print(f"reused {target}")
                if not dates.get(name):
                    stamp = _dt.datetime.fromtimestamp(os.path.getmtime(target), _dt.timezone.utc)
                    dates[name] = stamp.date().isoformat()
                continue
            url = f"{BASE_URL}/{url_folder}/{country}.zip"
            dates[name] = _download(url, target, user_agent) or _dt.date.today().isoformat()
    with open(record, "w", encoding="utf-8") as handle:
        json.dump(dates, handle, indent=1, sort_keys=True)
    return dates


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
def _rows(path: str, member: str):
    """The tab-separated rows of ``member`` in the archive ``path``."""
    with zipfile.ZipFile(path) as archive:
        with archive.open(member) as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8"):
                line = line.rstrip("\n").rstrip("\r")
                if line:
                    yield line.split("\t")


def alternate_names(work: str) -> dict:
    """``{geonameid: [(language, name, preferred), …]}`` of the names that count."""
    names = {}
    for country in COUNTRIES:
        path = os.path.join(work, "alternatenames", f"{country}.zip")
        for row in _rows(path, f"{country}.txt"):
            if len(row) < 4:
                continue
            language, name = row[2], row[3].strip()
            colloquial = len(row) > 6 and row[6] == "1"
            historic = len(row) > 7 and row[7] == "1"
            if (language not in KEY_LANGUAGES or historic or colloquial or not name
                    or len(name) > MAX_NAME or not latin(name)):
                continue
            if language != "abbr" and any(char.isdigit() for char in name):
                continue
            names.setdefault(row[1], []).append((language, name, len(row) > 4 and row[4] == "1"))
    return names


def _chosen(alternates, language, default):
    preferred = [n for lang, n, pref in alternates if lang == language and pref]
    others = [n for lang, n, _pref in alternates if lang == language]
    return (preferred or others or [default])[0]


def english_name(name_de: str, name_en: str) -> str:
    """``name_en`` when it is a name of its own, "" when it is the German name or a
    shortening of it (its folded form starts a search key of the German one: "Zurich"
    for "Zürich", "Bad Toelz" for "Bad Tölz", "Garching" for "Garching bei München")."""
    english = fold(name_en)
    if not english or any(key.startswith(english) for key in keys_of(name_de)):
        return ""
    return name_en


def build_places(work: str) -> list:
    """The rows of ``places_dach.tsv.gz`` (tuples of strings, sorted)."""
    regions = {}
    for country in COUNTRIES:
        for row in _rows(os.path.join(work, "dump", f"{country}.zip"), f"{country}.txt"):
            if row[6] == "A" and row[7] == "ADM1":
                regions[(country, row[10])] = DE_STATES.get(row[1], row[1])
    alternates = alternate_names(work)
    places = []
    for country in COUNTRIES:
        for row in _rows(os.path.join(work, "dump", f"{country}.zip"), f"{country}.txt"):
            if row[6] != "P" or row[7] in SKIP_CODES:
                continue
            name = row[1].strip()
            if not name:
                continue
            try:
                lat, lon = float(row[4]), float(row[5])
                population = int(row[14] or 0)
            except ValueError:
                continue
            alts = alternates.get(row[0], [])
            name_de = _chosen(alts, "de", name)
            name_en = english_name(name_de, _chosen(alts, "en", name))
            keys = keys_of(name) | keys_of(row[2]) | keys_of(name_de) | keys_of(name_en)
            for _language, alt, _preferred in alts:
                keys |= keys_of(alt)
            keys.discard("")
            places.append((
                name_de, name_en, "|".join(sorted(keys)), f"{lat:.5f}", f"{lon:.5f}", country,
                regions.get((country, row[10]), ""), str(population), row[7],
            ))
    places.sort(key=lambda p: (-int(p[7]), p[0], p[5], p[3], p[4]))
    return places


def _names_places(text: str, place_keys) -> bool:
    """``text`` is the name of a place of the list, or two such names one after the other
    ("Stuttgart Sonnenberg", "Grünheide (Mark) Mönchwinkel")."""
    words = fold(text).split()
    if " ".join(words) in place_keys:
        return True
    return any(
        " ".join(words[:i]) in place_keys and " ".join(words[i:]) in place_keys
        for i in range(1, len(words))
    )


def build_postal(work: str, place_keys=frozenset()) -> list:
    """The rows of ``postal_dach.tsv.gz`` (tuples of strings, sorted).  A row without a
    position accuracy (GeoNames: mostly the codes of large customers and post office boxes,
    "Max-Planck-Institut für Plasmaphysik") stays only when its place is one of
    ``place_keys`` (:func:`_names_places`)."""
    postal = []
    for country in COUNTRIES:
        seen = set()
        for row in _rows(os.path.join(work, "zip", f"{country}.zip"), f"{country}.txt"):
            if len(row) < 11 or not row[9].strip() or not row[10].strip():
                continue
            code, place = row[1].strip(), row[2].strip()
            if not code or not place or (code, place) in seen:
                continue
            accuracy = row[11].strip() if len(row) > 11 else ""
            if not accuracy and not _names_places(place, place_keys):
                continue
            try:
                lat, lon = float(row[9]), float(row[10])
            except ValueError:
                continue
            seen.add((code, place))
            region = DE_STATES.get(row[3].strip(), row[3].strip())
            postal.append((country, code, place, region, f"{lat:.4f}", f"{lon:.4f}"))
    postal.sort(key=lambda p: (p[0], p[1], p[2]))
    return postal


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------
def _write_gz(path: str, header: str, rows) -> int:
    text = header + "\n" + "".join("\t".join(row) + "\n" for row in rows)
    data = gzip.compress(text.encode("utf-8"), 9, mtime=0)
    with open(path, "wb") as handle:
        handle.write(data)
    return len(data)


NOTICE = """\
Offline list of towns and postal codes (Germany, Austria, Switzerland)
=====================================================================

places_dach.tsv.gz and postal_dach.tsv.gz are made from GeoNames data by
scripts/build_places.py ({today}).  The Project location window uses them for the
suggestions while typing and for the search without an internet connection
(gui/core/places.py).

Source: GeoNames, https://www.geonames.org (data of {data_date})
    {base}/dump/DE.zip, AT.zip, CH.zip
    {base}/dump/alternatenames/DE.zip, AT.zip, CH.zip
    {base}/zip/DE.zip, AT.zip, CH.zip
Licence: Creative Commons Attribution 4.0 (CC BY 4.0),
    https://creativecommons.org/licenses/by/4.0/

Changes made: filtered to the populated places (feature class P without historical,
abandoned and destroyed places and religious centres) and the postal codes of DE, AT and
CH (without the rows of large customers and post office boxes that name no place); names
limited to German, English, French, Italian, Romansh, Swiss German, Bavarian and
abbreviations; the German states given their German names; names folded into search keys
(lower case, without accents, umlauts also as ae/oe/ue); coordinates rounded (places 5,
postal codes 4 decimals); reformatted as tab-separated text.

{places:,} places, {postal:,} postal code rows.
"""


def write(out_dir: str, places: list, postal: list, dates: dict) -> dict:
    """Write the two lists and ``NOTICE.txt`` into ``out_dir``; their sizes in bytes."""
    os.makedirs(out_dir, exist_ok=True)
    place_date = max((d for k, d in dates.items() if not k.startswith("zip/")), default="")
    postal_date = max((d for k, d in dates.items() if k.startswith("zip/")), default="")
    sizes = {
        "places_dach.tsv.gz": _write_gz(
            os.path.join(out_dir, "places_dach.tsv.gz"),
            f"{PLACES_HEADER}\t{SOURCE_TEXT}\t{' '.join(COUNTRIES)}\t{place_date}", places),
        "postal_dach.tsv.gz": _write_gz(
            os.path.join(out_dir, "postal_dach.tsv.gz"),
            f"{POSTAL_HEADER}\t{SOURCE_TEXT}\t{' '.join(COUNTRIES)}\t{postal_date}", postal),
    }
    notice = NOTICE.format(
        today=_dt.date.today().isoformat(), data_date=max(place_date, postal_date),
        base=BASE_URL, places=len(places), postal=len(postal),
    )
    with open(os.path.join(out_dir, "NOTICE.txt"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(notice)
    return sizes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--work", help="keep the downloaded archives in this folder")
    parser.add_argument("--out", default=OUT_DIR, help="where the list is written")
    parser.add_argument("--user-agent", default=USER_AGENT, help="User-Agent of the requests")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    work = os.path.abspath(args.work) if args.work else tempfile.mkdtemp(prefix="optigeos_places_")
    try:
        os.makedirs(work, exist_ok=True)
        dates = fetch(work, args.user_agent)
        places = build_places(work)
        place_keys = {key for row in places for key in row[2].split("|")}
        postal = build_postal(work, place_keys)
        sizes = write(os.path.abspath(args.out), places, postal, dates)
    finally:
        if not args.work:
            shutil.rmtree(work, ignore_errors=True)
    print(f"places: {len(places):,} rows, {sizes['places_dach.tsv.gz'] / 1e6:.2f} MB; "
          f"postal codes: {len(postal):,} rows, {sizes['postal_dach.tsv.gz'] / 1e6:.2f} MB; "
          f"{time.perf_counter() - started:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
