# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The offline list of towns and postal codes of the place search (batch T3).

The Project location window searches with Nominatim (:mod:`gui.core.geocoder`, online,
on Enter only).  This module gives it, without any network request,

* **suggestions while typing** (:func:`suggest`; Nominatim forbids autocompletion), and
* **the search when the service cannot be reached** (:func:`search_address`),

from ``data/places/places_dach.tsv.gz`` (116,000 populated places of Germany, Austria
and Switzerland) and ``postal_dach.tsv.gz`` (39,000 postal code rows), built from
GeoNames (CC BY 4.0) by ``scripts/build_places.py``, which also describes the format
(version 1).  A file of another version counts as missing (:func:`available` False);
the window then behaves as before.

Loading takes about half a second in a background thread (:func:`preload`) and keeps
about 24 MB; a suggestion takes 0.1 to 30 ms.  Matching ignores case and accents, takes
ä/ö/ü written as ae/oe/ue ("Koeln") and knows the German, English, French and Italian
names and the abbreviations ("Munich", "Genf", "Cologne").  Exact matches come first,
then names that start with the text, then names with words that start with the words of
the text; each group by population.  No Qt, no translations: the labels are place names.
"""

from __future__ import annotations

import bisect
import gzip
import logging
import os
import re
import threading
import unicodedata
from array import array
from dataclasses import dataclass

from gui.core import paths

_log = logging.getLogger(__name__)

DATA_DIR = os.path.join(paths.project_root(), "data", "places")
PLACES_FILE, POSTAL_FILE = "places_dach.tsv.gz", "postal_dach.tsv.gz"
ATTRIBUTION = "GeoNames (CC BY 4.0)"
#: the first field of each file's header line (file format version 1)
PLACES_HEADER = "#OptiGeoS places 1"
POSTAL_HEADER = "#OptiGeoS postal codes 1"

_POSTAL_ZOOM = 14
_POSTAL_ONLY = re.compile(r"^\d{2,5}$")
_POSTAL_FIRST = re.compile(r"^(\d{2,5})\s+(\S.*)$")
_POSTAL_IN_TEXT = re.compile(r"\b\d{4,5}\b")
_HIGH = "\U0010ffff"  # sorts after every key: the end of a prefix range


@dataclass(frozen=True)
class Town:
    """A place of the offline list; shaped like :class:`gui.core.geocoder.Place`
    (``name``, ``lat``, ``lon``, ``bounds``) so the window treats both alike."""

    name: str  # the label shown, e.g. "Garching bei München, Bayern (DE)"
    lat: float
    lon: float
    bounds: None = None
    zoom: int = 14
    country: str = ""
    region: str = ""
    population: int = 0
    kind: str = "town"  # "town" | "postal"


class _Index:
    """The loaded list: the raw place lines (parsed only when shown), their search keys
    sorted with the line number of each, and the postal rows sorted by code."""

    def __init__(self, lines, keys, rows, postal):
        self.lines = lines  # list[str]: row i of places_dach.tsv.gz (header removed)
        self.keys = keys  # list[str], sorted
        self.rows = rows  # array("i"): the line of each key
        self.postal = postal  # list[(code, line)], sorted
        self.codes = [code for code, _line in postal]


_LOCK = threading.Lock()
#: "thread": the loading thread (None before :func:`preload`); "index": the :class:`_Index`
#: once loaded, False when loading failed, None before
_STATE = {"thread": None, "index": None}


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------
def _path(name: str) -> str:
    return os.path.join(DATA_DIR, name)


def _header_ok(path: str, header: str) -> bool:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            first = handle.readline()
    except (OSError, EOFError, UnicodeDecodeError):
        return False
    return first.split("\t", 1)[0].rstrip("\n") == header


def available() -> bool:
    """Both files are there and have format version 1."""
    return _header_ok(_path(PLACES_FILE), PLACES_HEADER) and _header_ok(
        _path(POSTAL_FILE), POSTAL_HEADER
    )


def _read_lines(path: str, header: str) -> list:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        lines = handle.read().split("\n")
    if not lines or lines[0].split("\t", 1)[0] != header:
        raise ValueError(f"{os.path.basename(path)}: not format version 1")
    return [line for line in lines[1:] if line]


def _load() -> _Index:
    lines = _read_lines(_path(PLACES_FILE), PLACES_HEADER)
    pairs = []
    for number, line in enumerate(lines):
        for key in line.split("\t", 3)[2].split("|"):
            if key:
                pairs.append((key, number))
    pairs.sort()
    keys = [key for key, _number in pairs]
    rows = array("i", (number for _key, number in pairs))
    postal = []
    for line in _read_lines(_path(POSTAL_FILE), POSTAL_HEADER):
        parts = line.split("\t", 2)
        if len(parts) == 3:
            postal.append((parts[1], line))
    postal.sort()
    return _Index(lines, keys, rows, postal)


def _load_quietly() -> None:
    try:
        _STATE["index"] = _load()
    except (OSError, EOFError, ValueError, UnicodeDecodeError, IndexError):
        _log.warning("the offline list of places could not be loaded", exc_info=True)
        _STATE["index"] = False


def preload() -> None:
    """Start loading the list in a background thread (once; nothing when the files are
    missing).  :func:`ready` says when it is there."""
    with _LOCK:
        if _STATE["thread"] is not None or not available():
            return
        thread = threading.Thread(target=_load_quietly, name="places", daemon=True)
        _STATE["thread"] = thread
        thread.start()


def ready() -> bool:
    """The list is loaded (:func:`suggest` and :func:`search_address` answer)."""
    return isinstance(_STATE["index"], _Index)


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------
def fold(text) -> str:
    """The search form of a text: ß → ss, accents removed, case folded, every character
    other than a letter or digit a space, spaces collapsed ("Straße Ä-Ö" → "strasse a o")."""
    text = str(text).replace("ß", "ss").replace("ẞ", "ss")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def _variants(query: str) -> list:
    """The query, and with a leading "st " written "sankt " (or the other way round)."""
    if query.startswith("st "):
        return [query, "sankt " + query[3:]]
    if query.startswith("sankt "):
        return [query, "st " + query[6:]]
    return [query]


def _zoom(population: int, code: str) -> int:
    if code == "PPLX":  # a section of a town
        return 15
    if population >= 100_000:
        return 12
    if population >= 10_000:
        return 13
    if population >= 1_000:
        return 14
    return 15


def _town(line: str, language: str) -> Town:
    name_de, name_en, _keys, lat, lon, country, region, population, code = line.split("\t")
    name = name_en if language == "en" and name_en else name_de
    label = f"{name}, {region} ({country})" if region else f"{name} ({country})"
    pop = int(population or 0)
    return Town(label, float(lat), float(lon), None, _zoom(pop, code), country, region, pop)


def _postal_town(line: str) -> Town:
    country, code, place, region, lat, lon = line.split("\t")
    label = f"{code} {place}, {region} ({country})" if region else f"{code} {place} ({country})"
    return Town(label, float(lat), float(lon), None, _POSTAL_ZOOM, country, region, 0, "postal")


def _is_section(line: str) -> bool:
    return line.rsplit("\t", 1)[-1] == "PPLX"


def _unique(towns, limit: int) -> list:
    """``towns`` without repeated labels (the first stays), at most ``limit``."""
    seen, out = set(), []
    for town in towns:
        if town.name in seen:
            continue
        seen.add(town.name)
        out.append(town)
        if len(out) >= limit:
            break
    return out


def _postal_prefix(index: _Index, prefix: str, first_word: str = "") -> list:
    """The postal rows whose code starts with ``prefix`` (sorted by code); with
    ``first_word`` only those whose folded place starts with it."""
    lo = bisect.bisect_left(index.codes, prefix)
    hi = bisect.bisect_left(index.codes, prefix + _HIGH)
    lines = [line for _code, line in index.postal[lo:hi]]
    if first_word:
        lines = [ln for ln in lines if fold(ln.split("\t", 3)[2]).startswith(first_word)]
    return lines


def _ranked_rows(index: _Index, query: str, limit: int) -> dict:
    """``{row: tier}`` of the places matching the folded ``query``: 0 a key equals it,
    1 a key starts with it, 2 (only while fewer than ``limit``) every word of it starts a
    word of a key."""
    found = {}
    for variant in _variants(query):
        lo = bisect.bisect_left(index.keys, variant)
        hi = bisect.bisect_left(index.keys, variant + _HIGH)
        for position in range(lo, hi):
            row = index.rows[position]
            tier = 0 if index.keys[position] == variant else 1
            if tier < found.get(row, 3):
                found[row] = tier
    if len(found) < limit:
        for variant in _variants(query):
            words = variant.split()
            longest = max(words, key=len)
            keys, rows = index.keys, index.rows
            for position in [i for i, key in enumerate(keys) if longest in key]:
                row = rows[position]
                if row in found:
                    continue
                key_words = keys[position].split()
                if all(any(kw.startswith(w) for kw in key_words) for w in words):
                    found[row] = 2
    return found


def _ordered(index: _Index, found: dict) -> list:
    """The rows of ``found`` by tier, sections of towns last, then population (the file
    is sorted by population, so the row number)."""
    return sorted(found, key=lambda row: (found[row], _is_section(index.lines[row]), row))


def suggest(text, language: str = "en", limit: int = 8) -> list:
    """Up to ``limit`` places (:class:`Town`) for a text being typed; [] while the list is
    not loaded or the text has fewer than 2 letters or digits.  Digits only (2 to 5):
    the postal codes starting with them; digits and words: those codes whose place starts
    with the first word; otherwise the places by tier and population.  ``language`` "en"
    shows English names where a place has one."""
    index = _STATE["index"]
    query = fold(text)
    if not isinstance(index, _Index) or len(query) < 2 or limit <= 0:
        return []
    if _POSTAL_ONLY.match(query):
        return _unique((_postal_town(ln) for ln in _postal_prefix(index, query)), limit)
    match = _POSTAL_FIRST.match(query)
    if match:
        first = match.group(2).split()[0]
        lines = _postal_prefix(index, match.group(1), first)
        return _unique((_postal_town(ln) for ln in lines), limit)
    found = _ranked_rows(index, query, limit)
    towns = (_town(index.lines[row], language) for row in _ordered(index, found))
    return _unique(towns, limit)


def _clear_best(index: _Index, found: dict) -> dict:
    """Of several exact matches, only the first when it is clearly the place meant: at
    least ten times the population of the next ("München": the city, not the hamlets)."""
    exact = [row for row in _ordered(index, found) if found[row] == 0]
    if len(exact) < 2:
        return {row: 0 for row in exact} if exact else found

    def population(row):
        return int(index.lines[row].split("\t")[7] or 0)

    if population(exact[0]) >= 10 * max(population(exact[1]), 1):
        return {exact[0]: 0}
    return {row: 0 for row in exact}


def search_address(text, language: str = "en", limit: int = 5) -> list:
    """The places for a search text that the search service could not answer.  A postal
    code (4 or 5 digits) gives its rows, those whose place starts with the words next to
    the code first.  Otherwise each comma part, from the last to the first, without
    digits: its exact matches (only the clear best of them, see :func:`_clear_best`),
    else its suggestions; the first part with a result counts.  [] when nothing matches
    or the list is not loaded."""
    index = _STATE["index"]
    if not isinstance(index, _Index) or limit <= 0:
        return []
    raw = str(text or "")
    parts = [part for part in raw.split(",") if part.strip()]
    for match in _POSTAL_IN_TEXT.finditer(raw):
        code = match.group(0)
        lo = bisect.bisect_left(index.codes, code)
        hi = bisect.bisect_right(index.codes, code)
        if lo == hi:
            continue
        lines = [line for _code, line in index.postal[lo:hi]]
        near = next((p for p in parts if code in p), "")
        words = fold(near.replace(code, " "))
        if words:
            first = words.split()[0]

            def score(line, words=words, first=first):
                place = fold(line.split("\t", 3)[2])
                return 0 if place.startswith(words) else 1 if place.startswith(first) else 2

            lines.sort(key=score)
        return _unique((_postal_town(ln) for ln in lines), limit)
    for part in reversed(parts):
        query = fold(re.sub(r"\d+", " ", part))
        if len(query) < 2:
            continue
        found = _clear_best(index, _ranked_rows(index, query, limit))
        if found:
            towns = (_town(index.lines[row], language) for row in _ordered(index, found))
            return _unique(towns, limit)
    return []


__all__ = [
    "ATTRIBUTION",
    "DATA_DIR",
    "PLACES_FILE",
    "POSTAL_FILE",
    "Town",
    "available",
    "fold",
    "preload",
    "ready",
    "search_address",
    "suggest",
]
