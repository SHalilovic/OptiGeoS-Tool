# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the report: "Bericht" and "Kurzbericht" from one data basis (batch T2),
in German or English and for several BHE systems of a joint run (batch T3).

    python -B test/checks/report_check.py [--part outline,settings,...]

Parts (all by default; ``--part`` takes a comma-separated list):

- ``outline``: the keys are unique; the Bericht's chapter titles are the project partner's 11 headings and
  "Anlagen", the Kurzbericht's his 5 and "Freigabe und optionale Anlagen"; the default
  parts hold every required key; ``normalize_parts`` adds the required keys and drops
  orphans, unknown keys and keys of the other document; every item has an English title;
  the English document titles and file labels.
- ``settings``: ``report_settings`` / ``set_report_settings`` round trip; a project of an
  earlier version reads as the Bericht with its default parts, the current results, the
  language of the program and the default systems (``language`` / ``systems`` None);
  storing "en" and [2] reads back and keeps every other key; ``details_of`` fills the
  defaults; ``missing_texts``.
- ``calls``: the report modules keep every translate / tr / bind / QT_TRANSLATE_NOOP call
  on one line.
- ``lang``: ``report_lang`` (numbers, dates, months, nested ``use``, German outside a
  build; a language-neutral note in either language, a plain note as stored).
- ``texts``: texts of the facts without a run (a variable flow names the regime at the
  minimum and at the design flow, monthly data without peaks, hot water from the load
  file, the photo annex names each system "EWS-Anlage n").
- ``documents``: S5 simulated once (as the stage checks build it) and a scenario "Variante
  B": both German documents build; every chapter shows its tables; the variant table of
  chapter 8 is written with one column per variant ("Kenngröße" corner, a "Regime" row,
  the recommended column marked); the head has ``lang="de"``, the running footer and the
  page format; every table is fitted (``data-fit``); the groundwater row is the
  heat-transport velocity; gaps in a draft, none once released; a recommended scenario is
  marked; the overview map without tiles is replaced by its note; the compatibility
  wrapper; ``_criteria``; decimal commas; the convergence chart starts at iteration 0.
- ``english``: S5 in English (anchors present, German words absent, decimal points, the
  chart texts); the groundwater rows with and without a Darcy velocity q (German and
  English; the project overview's row); the note of peaks on a coarse common time step;
  run notes in the report's language and the line for notes stored as text.
- ``joint``: S3_multi_length (joint optimization, system 1 optimized, system 2 simulated)
  run once: the default systems, ``run_view`` / ``resolve_systems``; the report of
  system 1 names system 2 as a neighbouring system with its key data; the report of both
  systems (a value column per system, an ``<h3>`` per system, group rows, the state of
  the optimization in German, system 2's variant with its 8 BHEs, English "(converged)");
  the Kurzbericht of both as a PDF of at most 6 pages.
- ``pdf``: the S5 Kurzbericht printed with ``report_print.write_pdf`` (the real page
  margins) has 3 to 5 pages and "Seite n von N" on its pages.
- ``window`` (run after the report window of T3 exists): the report window on S5 (the
  document switch, locked parts, the report details, the recommended scenario, the file
  name) and on the joint run of S3 (two system boxes, box 1 ticked and locked, ticking box
  2 stores [1, 2], English stores "en" and names the file "…_Report_<date>", the preview of
  both systems is printed).

It never contacts the internet (the overview map is asked from a stub) and works in a
temporary folder.  Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import ast
import copy
import functools
import os
import re
import shutil
import sys
import tempfile
import time
import types
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="optigeos_report_check_")
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(TMP, "data"))
os.environ.setdefault("OPTIGEOS_LOG_DIR", os.path.join(TMP, "logs"))

FAILED = []
PARTS = ("outline", "settings", "calls", "lang", "texts", "documents", "english", "joint", "pdf",
         "window")
_STATE = {}

# the project partner's headings (Struktur_Bericht_… / Struktur_Kurzbericht_…, numbers taken off)
PETR_BERICHT = [
    "Zusammenfassung und Dimensionierungsergebnis",
    "Aufgabenstellung und Projektgrundlagen",
    "Standort und Anlagenkonzept",
    "Technische Systembeschreibung",
    "Geologische und geothermische Grundlagen",
    "Haustechnische Randbedingungen",
    "Berechnungs- und Dimensionierungsmethodik",
    "Untersuchte Varianten",
    "Simulationsergebnisse und Bewertung",
    "Vorzugsvariante und Anlagenplanung",
    "Fazit, Gültigkeitsbedingungen und weitere Planung",
    "Anlagen",
]
PETR_KURZ = [
    "Aufgabenstellung und Dimensionierungsergebnis",
    "Berechnungsgrundlagen",
    "Berechnungsmethodik und Bewertungskriterien",
    "Simulationsergebnisse",
    "Empfehlung, Gültigkeitsbedingungen und Hinweise",
    "Freigabe und optionale Anlagen",
]
NEW_MODULES = (
    "gui/core/report_outline.py",
    "gui/core/report_details.py",
    "gui/core/report_facts.py",
    "gui/core/report_document.py",
    "gui/core/report_lang.py",
    "gui/dialogs/report_details_dialog.py",
    "gui/dialogs/report_dialog.py",
)
#: German words an English report must not contain (report_lang §6 item 4)
GERMAN_ANCHORS = ("Tabelle ", "Abbildung ", "Kenngröße", "eingehalten", "Bohrmeter",
                  "Angaben ergänzen", "Abstandsgeschwindigkeit")
#: further German words an English report should not contain (reported as a note)
GERMAN_WORDS = (" und ", " der ", " die ", " das ", " mit ", " nicht ", " je ", "Sonde",
                "Anlage", "Jahre", "Wärme", "Kälte", "Grundwasser", "Erdreich", "Untergrund",
                "Verfüllung", "Spitze", "berechnet", "Projektangabe", "ä", "ö", "ü", "ß")


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def note(text):
    print(f"note  {text}", flush=True)


# ---------------------------------------------------------------------------
# HTML reading
# ---------------------------------------------------------------------------
class _Doc(HTMLParser):
    """Headings (h2, h3), tables (caption, data-part, class of each row, cells) and figures
    (data-part) of a report."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.h2, self.h3, self.tables, self.figures = [], [], [], []
        self._in_h = None
        self._caption = None
        self._tcap = False
        self._table = None
        self._row = None
        self._cell = None
        self._head = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("h2", "h3"):
            self._in_h = tag
            getattr(self, tag).append("")
        elif tag == "div" and "tcap" in (attrs.get("class") or ""):
            self._tcap = True
            self._caption = ""
        elif tag == "table":
            self._table = {"caption": self._caption, "part": attrs.get("data-part"),
                           "header": [], "rows": [], "classes": [],
                           "cls": attrs.get("class"), "fit": attrs.get("data-fit")}
            self._caption = None
        elif tag == "thead":
            self._head = True
        elif tag == "tbody":
            self._head = False
        elif tag == "tr" and self._table is not None:
            self._row = []
            if not self._head:
                self._table["classes"].append(attrs.get("class"))
        elif tag in ("td", "th") and self._row is not None:
            self._cell = ""
        elif tag == "figure":
            self.figures.append(attrs.get("data-part"))

    def handle_endtag(self, tag):
        if tag in ("h2", "h3"):
            self._in_h = None
        elif tag == "div" and self._tcap:
            self._tcap = False
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(self._cell.strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._head:
                self._table["header"] = self._row
            else:
                self._table["rows"].append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if self._in_h:
            getattr(self, self._in_h)[-1] += data
        if self._tcap:
            self._caption += data
        if self._cell is not None:
            self._cell += data

    def table(self, caption_part=None, part=None):
        for table in self.tables:
            if part is not None and table["part"] != part:
                continue
            if caption_part is not None and caption_part not in (table["caption"] or ""):
                continue
            return table
        return None


def _row(table, name):
    for row in (table or {}).get("rows", []):
        if row and row[0] == name:
            return row
    return None


def _numbers(headings):
    out = []
    for text in headings:
        match = re.match(r"\s*(\d+)\s", text.replace("\xa0", " "))
        if match:
            out.append(int(match.group(1)))
    return out


def _plain(html_text) -> str:
    """The visible text of a report (styles, images and tags taken out)."""
    import html as html_mod

    body = re.sub(r"<style.*?</style>", "", html_text, flags=re.S)
    body = re.sub(r"<head.*?</head>", "", body, flags=re.S)
    body = re.sub(r'src="[^"]*"', "", body)
    return html_mod.unescape(re.sub(r"<[^>]+>", " ", body))


def _table_html(html_text, part):
    return re.findall(r'<table[^>]*data-part="' + part + r'".*?</table>', html_text, re.S)


# ---------------------------------------------------------------------------
# outline
# ---------------------------------------------------------------------------
def check_outline():
    print("\noutline", flush=True)
    from gui.core import report_outline as ro

    keys = [entry.key for d in ro.DOCUMENTS for entry in ro.items(d)]
    check(len(keys) == len(set(keys)), f"outline: {len(keys)} keys, all unique")
    titles = [c.title_de for c in ro.chapters("bericht")]
    check(titles == PETR_BERICHT, "outline: Bericht chapters are the project partner's 11 headings and 'Anlagen'")
    numbers = [c.number for c in ro.chapters("bericht")]
    check(numbers == list(range(1, 12)) + [None], f"outline: the project partner's numbers 1-11 ({numbers})")
    titles = [c.title_de for c in ro.chapters("kurzbericht")]
    check(titles == PETR_KURZ, "outline: Kurzbericht chapters are the project partner's 5 blocks and the release")
    for document in ro.DOCUMENTS:
        defaults = set(ro.default_parts(document))
        check(ro.required_keys(document) <= defaults,
              f"outline: default parts of {document} hold every required key")
        check(ro.normalize_parts(document, None) == ro.default_parts(document),
              f"outline: normalize_parts({document}, None) = default parts")
    required = [e.key for e in ro.items("bericht") if e.required]
    got = ro.normalize_parts("bericht", ["b3_site_plan", "unknown", "k1_result"])
    check(got == required, "outline: normalize_parts adds required, drops orphans, unknown and "
          f"other-document keys ({got})")
    got = ro.normalize_parts("bericht", ["b3_site", "b3_site_plan", "b2_documents"])
    check("b3_site_plan" in got and "b2_documents" not in got and got.index("b3_site") < got.index("b3_site_plan"),
          "outline: a ticked chapter keeps its figure; a child of an unticked chapter is dropped")
    check(ro.item("b9_fluid").required and ro.item("k4_fluid").required and ro.item("b1_result").required,
          "outline: b1_result, b9_fluid and k4_fluid are required")
    check(all(e.label for d in ro.DOCUMENTS for e in ro.items(d)), "outline: every item has a label")
    missing = [e.key for d in ro.DOCUMENTS for e in ro.items(d) if not e.title_en]
    check(not missing, f"outline: every item has an English title {missing or ''}")
    check(ro.title("b1_summary", "en") == "Summary and design result"
          and ro.title("b1_summary", "de") == PETR_BERICHT[0],
          "outline: title() in English and German")
    check(ro.document_title("bericht", "en") == "Report on the geothermal design"
          and ro.document_title("kurzbericht", "de") == ro.DOCUMENT_TITLES["kurzbericht"]
          and ro.file_label("bericht", "en") == "Report"
          and ro.file_label("kurzbericht", "en") == "Short_report"
          and ro.file_label("kurzbericht", "de") == "Kurzbericht",
          "outline: document titles and file labels in both languages")


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------
def check_settings():
    print("\nsettings", flush=True)
    from gui.core import project as pm
    from gui.core import report_details as rd

    empty = pm.report_settings({})
    check(empty == {"document": "bericht", "parts": {"bericht": None, "kurzbericht": None},
                    "recommended": None, "language": None, "systems": None},
          f"settings: a project without them: {empty}")
    old = {"report": {"template": "Kurzbericht – Einzelanlage", "sections": ["meta", "config"]}}
    read = pm.report_settings(old)
    check(read["document"] == "bericht" and read["parts"]["bericht"] is None
          and read["recommended"] is None and read["language"] is None and read["systems"] is None,
          f"settings: an old project reads as defaults (language and systems None): {read}")
    changed = pm.set_report_settings(old, document="kurzbericht",
                                     parts={"kurzbericht": ["k1_result", "k4_variants"]},
                                     recommended="v2")
    read = pm.report_settings(old)
    check(changed and read["document"] == "kurzbericht"
          and read["parts"]["kurzbericht"] == ["k1_result", "k4_variants"]
          and read["parts"]["bericht"] is None and read["recommended"] == "v2",
          f"settings: round trip {read}")
    check(old["report"].get("template") == "Kurzbericht – Einzelanlage"
          and old["report"].get("sections") == ["meta", "config"],
          "settings: the old template / sections stay in the file")
    check(not pm.set_report_settings(old, document="kurzbericht"),
          "settings: storing the same document again changes nothing")
    rd.set_details(old, {"company": "Musterplanung GmbH", "status": "nonsense", "extra": 1})
    details = rd.details_of(old)
    check(details["company"] == "Musterplanung GmbH" and details["status"] == "draft"
          and details["doc_version"] == "1.0" and details["extra"] == 1,
          "settings: details_of fills defaults, a bad status is a draft, unknown keys stay")
    read = pm.report_settings(old)
    check(read["document"] == "kurzbericht" and read["recommended"] == "v2"
          and old["report"].get("template"), "settings: set_details keeps the window's and old keys")
    pm.set_report_settings(old, parts={"bericht": ["b1_summary"]})
    check(old["report"]["details"]["company"] == "Musterplanung GmbH"
          and old["report"]["recommended"] == "v2"
          and pm.report_settings(old)["parts"]["kurzbericht"] == ["k1_result", "k4_variants"],
          "settings: set_report_settings keeps the details, the recommendation and the other document")
    changed = pm.set_report_settings(old, language="en", systems=[2])
    read = pm.report_settings(old)
    check(changed and read["language"] == "en" and read["systems"] == [2]
          and read["document"] == "kurzbericht" and read["recommended"] == "v2"
          and read["parts"]["kurzbericht"] == ["k1_result", "k4_variants"]
          and old["report"]["details"]["company"] == "Musterplanung GmbH"
          and old["report"].get("template") == "Kurzbericht – Einzelanlage",
          f"settings: language 'en' and systems [2] read back, the other keys kept ({read})")
    pm.set_report_settings(old, language=None, systems=None)
    read = pm.report_settings(old)
    check(read["language"] is None and read["systems"] is None and read["recommended"] == "v2",
          "settings: language None / systems None go back to the defaults")
    pm.set_report_settings(old, recommended=None)
    check(pm.report_settings(old)["recommended"] is None, "settings: recommended None = current results")
    check(rd.details_of({}) == rd.normalize(None) and rd.details_of({})["open_points"] == [],
          "settings: details of a project without them are the defaults")
    missing = rd.missing_texts(rd.DEFAULTS, "bericht", None)
    check(missing == ["company", "task", "scope", "site", "geology", "building", "variants"],
          f"settings: missing texts of an empty Bericht {missing}")
    check("variants" not in rd.missing_texts(rd.DEFAULTS, "bericht", None, variants=1),
          "settings: one variant needs no reason for the variants")
    missing = rd.missing_texts(rd.DEFAULTS, "kurzbericht", None)
    check(missing == ["company", "task", "building"], f"settings: missing texts of an empty Kurzbericht {missing}")


# ---------------------------------------------------------------------------
# one-line translate calls
# ---------------------------------------------------------------------------
def check_one_line_calls():
    print("\ncalls", flush=True)
    names = {"translate", "tr", "bind", "QT_TRANSLATE_NOOP"}
    bad = []
    for relative in NEW_MODULES:
        path = os.path.join(ROOT, relative)
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in names and node.lineno != node.end_lineno:
                bad.append(f"{relative}:{node.lineno}")
    check(not bad, f"translate / tr / bind / QT_TRANSLATE_NOOP calls on one line {bad or ''}")


# ---------------------------------------------------------------------------
# report_lang
# ---------------------------------------------------------------------------
def _backend_message():
    """``(English source, German)`` of a finished "Backend" text of app_de.ts without
    fields (None when there is none)."""
    import xml.etree.ElementTree as ET

    root = ET.parse(os.path.join(ROOT, "translations", "app_de.ts")).getroot()
    for context in root.findall("context"):
        if context.find("name").text != "Backend":
            continue
        for message in context.findall("message"):
            source = message.find("source").text or ""
            translation = message.find("translation")
            german = translation.text or ""
            if (translation.get("type") or german == "" or german == source or "{" in source
                    or "%" in source or "\n" in source
                    or any(sign in source + german for sign in "&<>\"'")):
                continue
            return source, german
    return None


def check_lang():
    print("\nlang", flush=True)
    from backend import i18n as backend_i18n
    from gui.core import report_lang as rl
    from gui.core.report_lang import T

    check(rl.code() == "de" and T("de", "en") == "de", "report_lang: German outside a build")
    check(rl.num(1234.5, 1) == "1234,5" and rl.num(1e-7) == "10⁻⁷" and rl.num(None) == "–",
          f"report_lang: num German {rl.num(1234.5, 1)!r}, {rl.num(1e-7)!r}")
    with rl.use("en"):
        english = (rl.num(1234.5, 1), rl.date("2026-11-25"), rl.month(2), rl.month_short(3),
                   rl.quote("B"), rl.system_name(2), rl.opt_state_text("not converged"),
                   T("de", "en"))
        with rl.use("de"):
            inner = (T("de", "en"), rl.num(2.5, 1), rl.date("2026-11-25"), rl.month(2))
        after = (rl.code(), T("de", "en"))
    check(english == ("1234.5", "2026-11-25", "February", "Mar", "“B”", "BHE system 2",
                      "not converged", "en"),
          f"report_lang: English numbers, dates, months, quotes, names, states {english}")
    check(inner == ("de", "2,5", "25.11.2026", "Februar") and after == ("en", "en")
          and rl.code() == "de",
          f"report_lang: a nested use() and back ({inner}, {after})")
    check(rl.opt_state_text("not converged") == "nicht konvergiert"
          and rl.system_name(1) == "EWS-Anlage 1" and rl.quote("B") == "„B“",
          "report_lang: German state, name and quotes")
    text, translated = rl.note("Ein Hinweis aus einer alten Berechnung.")
    check(text == "Ein Hinweis aus einer alten Berechnung." and translated is False,
          "report_lang.note: a plain text stays as stored (False)")
    message = _backend_message()
    if message is None:
        note("no finished 'Backend' text in app_de.ts: the note rendering is not checked")
        return
    source, german = message
    neutral = backend_i18n.ui_text(source)
    with rl.use("en"):
        en_text, en_ok = rl.note(neutral)
    with rl.use("de"):
        de_text, de_ok = rl.note(neutral)
    check(en_ok and de_ok and en_text == source and de_text == german,
          f"report_lang.note: a language-neutral note in English and German ({en_text[:40]!r} / "
          f"{de_text[:40]!r})")


# ---------------------------------------------------------------------------
# texts without a run
# ---------------------------------------------------------------------------
def check_texts():
    """Texts of the facts without a run (a variable flow, monthly data without peaks, hot
    water from the load file, the photo annex)."""
    from gui.core import demand_model, report_builder, report_document, report_facts

    print("\ntexts", flush=True)
    info = {"mode": "variable", "per_borehole_kg_s": 0.6, "design_kg_s": 15.0,
            "re_design": 3650.0, "rb_design": 0.11, "min_fraction": 0.3, "min_kg_s": 4.5,
            "re_min": 1095.0, "laminar": True, "laminar_share": 0.5, "laminar_below_kg_s": 0.378}
    flow = report_facts._flow(types.SimpleNamespace(metadata={"flow": info}), {}, 25, 1030.0)  # noqa
    want = "laminar beim Mindestvolumenstrom (Re 1095), turbulent bei Auslegung (Re 3650)"
    check(flow["regime_de"] == want and report_document._regime_text(flow) == want  # noqa
          and abs(flow["min_kg_s"] - 0.18) < 1e-12,
          f"variable flow: regime at the minimum and the design flow ({flow['regime_de']})")
    from gui.core import report_lang

    with report_lang.use("en"):
        english = report_facts.regime_text(flow)
    check(english == "laminar at the minimum flow rate (Re 1095), turbulent at the design flow "
          "rate (Re 3650)", f"variable flow in English: {english}")
    ground = {"source": "ground", "profile_values": [1000.0] * 12}
    summary = demand_model.summary(ground, 1)
    check(all(value is None for value in summary.peak_w.values())
          and all(value is None for value in summary.full_load_hours.values()),
          "monthly data without peaks: no peak, no full-load hours")
    loads = {"summary": summary, "kind": "ground", "conversion_de": None, "dhw_de": None,
             "free_cooling_limit": None}
    items = report_facts._validity(  # pylint: disable=protected-access
        {"n_bhe": 25, "length": None, "period": None, "d_min": None, "close_pairs": 0},
        {"fluid_name": "Wasser"}, loads, {"t0": None, "lam": None, "qgeo": None}, {}, flow,
        {"joint": []}, None)
    loads_item = items[1] if len(items) > 1 else ""
    check(items[0].endswith(f"; Strömung {want}.")
          and "ohne Lastspitzen (Monatsmittelwerte" in loads_item and "Spitze " not in loads_item,
          f"validity: the regime at both flows, loads without peaks ({loads_item})")
    demand = {"source": "building", "cop": "4", "dhw": True, "dhw_source": "profile",
              "dhw_cop": "3", "profile_values": [10000.0] * 8760, "profile_dhw": [2000.0] * 8760}
    text = report_builder._dhw_text(demand, 1)  # pylint: disable=protected-access
    check(text == "aus der Lastdatei, 17,5 MWh/a im Jahr 1, COP 3, Entzug 11,7 MWh/a (je Zeitschritt)",
          f"hot water from the load file: {text}")
    short = dict(demand, profile_dhw=[2000.0] * 100)
    text = report_builder._dhw_text(short, 1)  # pylint: disable=protected-access
    check("ungültig" in text and "Lastdatei" in text, f"hot water from the file, not valid: {text}")
    project = {"photos": {"1": [{"data": "AAAA", "format": "png", "caption": "Bohrplatz"}]}}
    parts = report_builder._photo_parts(project)  # pylint: disable=protected-access
    check(len(parts) == 2 and parts[0] == '<h4 class="keep-next">EWS-Anlage 1</h4>'
          and "Bild 1: Bohrplatz" in parts[1],
          f"photo annex: 'EWS-Anlage 1' below the annex heading ({parts[:1]})")
    check(report_builder._photo_parts(project, systems=[2]) == [],  # pylint: disable=protected-access
          "photo annex: only the photos of the reported systems")
    # batch P3 (S087): a supplied template in the report's language, one time format
    names = report_facts._template_name("Residential building")  # pylint: disable=protected-access
    with report_lang.use("en"):
        names = (names, report_facts._template_name("Residential building"),  # noqa
                 report_facts._month_year(29.95))  # pylint: disable=protected-access
    names += (report_facts._template_name("Mein Profil"),  # pylint: disable=protected-access
              report_facts._month_year(29.95))  # pylint: disable=protected-access
    check(names == ("Wohngebäude", "Residential building", "December, year 30", "Mein Profil",
                    "Dezember, Jahr 30"),
          f"template name in the report's language, month before year: {names}")


# ---------------------------------------------------------------------------
# S5 (documents, english, pdf, window)
# ---------------------------------------------------------------------------
def _app():
    if "app" not in _STATE:
        import run_checks as rc

        _STATE["app"] = rc._setup()  # pylint: disable=protected-access
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401  (QtWebEngine first)
    return _STATE["app"]


def simulate_s5():
    """``(project, states, run, operating years, id of "Variante B")`` of S5 (once)."""
    if "s5" in _STATE:
        return _STATE["s5"]
    _app()
    import run_checks as rc

    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter, run_cache
    from gui.core import project as pm

    project = rc._load_project(os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos"))
    states = rc._plant_states(project, "1")
    start, years, operate, plants = rc._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    t0 = time.perf_counter()
    sim = run_simulation(cfg)
    print(f"      S5 simulated in {time.perf_counter() - t0:.1f} s", flush=True)
    run = run_cache.new_run("simulation", inputs=run_cache.copy_inputs(project))
    run.update(sim=sim, array_index=1, array_name="EWS-Anlage 1", array_states=states)
    snapshot = pm.snapshot_of(project)
    snapshot["arrays"]["1"]["boundary"]["d_min"] = "6"
    version = pm.save_version(project, "Variante B", summary=run_cache.summary(run),
                              run=run_cache.encode_run(run), snapshot=snapshot)
    _STATE["s5"] = (project, states, run, operate, version["id"])
    return _STATE["s5"]


def check_documents():
    import numpy as np

    from gui.core import demand_model, geo, report_builder, report_details, report_document
    from gui.core import report_outline

    print("\ndocuments (S5, German)", flush=True)
    s5_project, states, run, years, vid = simulate_s5()
    project = copy.deepcopy(s5_project)

    def build(document, **kwargs):
        args = dict(array_index=1, array_name="EWS-Anlage 1", years=years, current=run)
        args.update(kwargs)
        return report_document.build_html(project, states, run, document=document, **args)

    t0 = time.perf_counter()
    bericht = build("bericht")
    t1 = time.perf_counter()
    kurz = build("kurzbericht")
    print(f"      Bericht {t1 - t0:.1f} s ({len(bericht) // 1024} KB), Kurzbericht "
          f"{time.perf_counter() - t1:.1f} s ({len(kurz) // 1024} KB)", flush=True)
    _STATE["kurz"] = kurz
    doc = _Doc(bericht)

    # the head and the fit
    head = bericht[: bericht.index("<body")]
    check('<html lang="de">' in head and '<meta name="ogs-footer" content="' in head
          and '<meta name="ogs-page-format" content="Seite %1 von %2">' in head
          and "@bottom-right" in head and "@bottom-left" in head,
          "head: lang de, the running footer, the page format and the @page boxes")
    footer = re.search(r'<meta name="ogs-footer" content="([^"]*)"', head)
    check(footer is not None and footer.group(1).endswith("· Bericht · Version 1.0 · Entwurf"),
          f"head: running footer {footer.group(1) if footer else None!r}")
    unfitted = [t["caption"] for t in doc.tables if not t["fit"]]
    check(not unfitted, f"every table of the Bericht is fitted (data-fit) {unfitted[:3] or ''}")
    check(not [t for t in _Doc(kurz).tables if not t["fit"]],
          "every table of the Kurzbericht is fitted (data-fit)")
    check("@page {\n    size: A4;\n    margin: 18mm 16mm;" not in bericht
          and "margin: 18mm 16mm 20mm 16mm" in bericht,
          "the page rule is report_layout's (18/16/20/16 mm), not report.css's")

    # every chapter and its tables
    result = doc.table(part="b1_result")
    check(result is not None and len(result["rows"]) == 11,
          f"b1: the result block has 11 rows ({None if result is None else len(result['rows'])})")
    check(result is not None and all(row[1] not in ("", None) for row in result["rows"]),
          "b1: every row of the result block has a value")
    check(doc.table("Status der Eingangsdaten") is not None, "b2: status of the inputs")
    site = doc.table("Standortdaten")
    meta = project["meta"]
    expected = geo.format_latlon(meta["lat"], meta["lon"])
    row = _row(site, "Standort (WGS 84)")
    check(row is not None and row[1] == expected, f"b3: 'Standort (WGS 84)' = {expected} ({row})")
    check(any(r[0].startswith("Koordinaten (ETRS89 / UTM zone 32N") for r in (site or {}).get("rows", [])),
          "b3: the projected coordinates name EPSG:25832")
    check(doc.table("EWS-Anlagen im Projekt") is None,
          "b3: no systems table for a project with one active system")
    bhe = doc.table("Sondendaten")
    row = _row(bhe, "Rohrabstand")
    check(row is not None and "70 mm (Mittelpunktabstand benachbarter Rohre)" in row[1],
          f"b4: Rohrabstand with its definition ({row})")
    geo_table = doc.table("Geothermische Kennwerte")
    check(geo_table is not None and geo_table["header"][-1] == "Unsicherheit"
          and _row(geo_table, "Bohrlochwiderstand Rb") is not None,
          "b5: geothermal parameters with source and uncertainty, Rb")
    check(_row(geo_table, "Grundwasser: Wärmetransportgeschwindigkeit v") is not None
          and "Abstandsgeschwindigkeit" not in bericht
          and "Grundwasserströmung: Wärmetransportgeschwindigkeit v = " in bericht
          and _row(geo_table, "Grundwasser: Darcy-Geschwindigkeit q (Eingabe)") is None,
          "b5: groundwater as the heat-transport velocity v (no Darcy row without q)")
    check(doc.table("Schichtenfolge") is not None, "b5: layer table")
    energy = doc.table("Energiebilanz")
    check(energy is not None and "Volllaststunden [h/a]" in energy["header"],
          "b6: energy table with full-load hours")
    for caption in ("Berechnungsparameter", "Hydraulik", "Kriterien"):
        check(doc.table(caption) is not None, f"b7: table '{caption}'")
    variants = doc.table(part="b8_variants")
    regime = _row(variants, "Regime")
    check(variants is not None and variants["header"] == [
        "Kenngröße", "Aktuelle Ergebnisse (Vorzugsvariante)", "Variante B"]
          and regime is not None and all(v in ("laminar", "turbulent") for v in regime[1:]),
          f"b8: one column per variant, a 'Regime' row ({None if variants is None else variants['header']})")
    b8 = _table_html(bericht, "b8_variants")
    check(len(b8) == 1 and '<th class="recommended">Aktuelle Ergebnisse (Vorzugsvariante)</th>' in b8[0]
          and '<td class="recommended">' in b8[0],
          "b8: the recommended variant's column is marked (th and td)")
    check(_row(variants, "Sonden") is not None and _row(variants, "Status") is not None,
          "b8: the rows are the quantities (Sonden … Status)")
    check(doc.table(part="b9_results") is not None, "b9: evaluation table")
    for caption in ("Finaler Ergebnisdatensatz", "Hydraulische Anforderungen"):
        check(doc.table(caption) is not None, f"b10: table '{caption}'")
    check('class="validity"' in bericht and "Volumenstrom mindestens" in bericht.split('class="validity"')[1],
          "b11: the validity box names the minimum flow")
    for part in ("b1_site_small", "b3_site_plan", "b4_cross_section", "b6_monthly", "b9_fluid",
                 "b9_fluid_year", "b9_soil_map", "b10_final_plan", "a_monthly"):
        check(part in doc.figures, f"figure {part}")
    for caption in ("Sondenkoordinaten", "Eingangsdaten im Überblick", "Simulationsparameter",
                    "Monatswerte (Jahr 1"):
        check(doc.table(caption) is not None, f"annex: table '{caption}'")
    headings = [h.replace("\xa0", " ") for h in doc.h2]
    check(_numbers(headings) == list(range(1, 12)), f"chapters numbered 1-11 ({_numbers(headings)})")
    check(re.search(r"Offene Punkte: 0 \(Kapitel 11\)", bericht) is not None,
          "b1: open points refer to chapter 11")
    check('<tr class="group">' not in bericht and "<h3>EWS-Anlage 1</h3>" not in bericht,
          "one system: no group rows and no system headings")

    # numbering without chapter 2
    parts = [k for k in report_outline.default_parts("bericht") if not k.startswith("b2_")]
    without = _Doc(build("bericht", parts=parts))
    heads = [h.replace("\xa0", " ").strip() for h in without.h2]
    check("2  Standort und Anlagenkonzept" in heads and _numbers(heads) == list(range(1, 11)),
          f"unticking chapter 2 renumbers the site chapter to 2 ({heads[:3]})")

    # monthly energies = summary = the run's ground load
    summary = demand_model.summary(states["demand"], years)
    ground = report_builder._ground_load(states, years)  # pylint: disable=protected-access
    values, hours = ground
    year = np.asarray(values[: 8760 // hours], dtype=float)
    extraction = float(np.sum(np.where(year > 0, year, 0.0)) * hours / 1e6)
    injection = float(np.sum(np.where(year < 0, -year, 0.0)) * hours / 1e6)
    drawn_e = float(np.sum(summary.ground_mwh["extraction"]))
    drawn_i = float(np.sum(summary.ground_mwh["injection"]))
    check(abs(drawn_e - summary.annual["extraction"]) < 0.01 and abs(drawn_i - summary.annual["injection"]) < 0.01
          and abs(drawn_e - extraction) < 0.01 and abs(drawn_i - injection) < 0.01,
          f"monthly energies {drawn_e:.2f} / {drawn_i:.2f} MWh = summary = run's ground load "
          f"({extraction:.2f} / {injection:.2f})")
    monthly = doc.table("Monatswerte (Jahr 1")
    year_row = _row(monthly, "Jahr")
    check(year_row is not None and year_row[4] == f"{summary.annual['extraction']:.1f}".replace(".", ",")
          and year_row[5] == f"{summary.annual['injection']:.1f}".replace(".", ","),
          f"annex: the monthly table's year row equals the summary ({year_row})")

    # Kurzbericht
    kdoc = _Doc(kurz)
    table = kdoc.table(part="k1_table")
    check(table is not None and len(table["rows"]) == 11 and _row(table, "Mindestvolumenstrom") is not None,
          "k1: design result with 'Mindestvolumenstrom'")
    technique = kdoc.table("Technik")
    check(technique is not None and _row(technique, "Spreizung") is not None
          and _row(technique, "Spreizung")[1] != "–", "k2: 'Spreizung' row with a value")
    check(kdoc.table("Energie") is not None and kdoc.table("Geothermische Parameter") is not None,
          "k2: energy and geothermal tables")
    check(kdoc.table("Bewertungskriterien") is not None and kdoc.table("Nachweis") is not None,
          "k3 / k4: criteria and proof")
    check("k4_fluid" in kdoc.figures and "k1_site_plan" in kdoc.figures and "k2_monthly" in kdoc.figures,
          "Kurzbericht figures: site plan, monthly loads, fluid temperatures")
    check('class="validity"' in kurz and "Voraussetzungen" in kurz and 'data-part="k6_release"' in kurz,
          "k5 / k6: box 'Voraussetzungen' and the release table")
    check(_numbers([h.replace("\xa0", " ") for h in kdoc.h2]) == [1, 2, 3, 4, 5],
          "Kurzbericht chapters numbered 1-5")
    check(report_outline.DOCUMENT_TITLES["kurzbericht"] in kurz, "Kurzbericht title")

    # gaps
    draft = build("bericht", details=report_details.DEFAULTS)
    released = build("bericht", details={**report_details.DEFAULTS, "status": "released"})
    check('class="todo"' in draft and '[Angaben ergänzen: Aufgabenstellung]' in draft,
          "gaps in a draft with empty details")
    check('class="todo"' not in released, "no gaps once released")
    filled = build("bericht", details={**report_details.DEFAULTS, "task": "Heizen & Kühlen <Büro>",
                                        "company": "Musterplanung GmbH"})
    check("Heizen &amp; Kühlen &lt;Büro&gt;" in filled and "Musterplanung GmbH" in filled,
          "details texts appear as entered (escaped)")

    # a recommended scenario
    stored = None
    for version in project.get("versions") or []:
        if version.get("id") == vid:
            stored = version
    from gui.dialogs.scenarios_dialog import run_of_version

    scenario_run = run_of_version(stored, None)
    html = report_document.build_html(project, states, scenario_run, document="bericht",
                                      array_index=1, array_name="EWS-Anlage 1", years=years,
                                      recommended_id=vid, current=run)
    table = _Doc(html).table(part="b8_variants")
    names = (table or {}).get("header", [])[1:]
    b8 = _table_html(html, "b8_variants")
    check(table is not None and "Variante B (Vorzugsvariante)" in names and b8
          and '<th class="recommended">Variante B (Vorzugsvariante)</th>' in b8[0],
          f"a recommended scenario is marked ({names})")
    check("Vorzugsvariante „Variante B“" in html, "the result names the recommended scenario")

    # the overview map without tiles
    from gui.core import basemap

    original = basemap.load_blocking
    basemap.load_blocking = lambda *args, **kwargs: None
    try:
        html = build("bericht", parts=report_outline.default_parts("bericht") + ["b3_overview_map"])
    finally:
        basemap.load_blocking = original
    check(report_document.OVERVIEW_MISSING in html, "overview map without tiles: its note instead")

    # the compatibility wrapper and the criteria rows
    compat = report_builder.build_html(project, states, run, "Kurzbericht – Einzelanlage", 1,
                                       "EWS-Anlage 1", years=years, sections=["meta"])
    check(report_outline.DOCUMENT_TITLES["kurzbericht"] in compat,
          "report_builder.build_html: an old 'Kurz…' template writes the Kurzbericht")
    rows, overall = report_builder._criteria(run["sim"], {"t_min": -3.0, "t_max": 40.0, "dt_max": None})  # noqa
    # batch P1 (B-07b): the label names the point the limits apply to (S5: the outlet)
    check(rows[0] == ("Min. Fluidtemperatur am Sondenausgang (Wärmepumpeneingang) (mit Spitzenlast)",
                      "9,14 °C", "-3,0 °C", True)
          and rows[2][2] == "nicht geprüft" and overall is True, f"_criteria keeps its text rows ({rows[0]})")

    # decimal commas (only the coordinates in degrees, versions and type names keep a point)
    type_name = str((states.get("ews") or {}).get("ews_type_name") or "")
    for name, text in (("Bericht", bericht), ("Kurzbericht", kurz)):
        dotted = _decimal_points(text, (expected, type_name))
        check(not dotted, f"{name}: numbers with a decimal comma ({dotted[:3]})")

    # the convergence chart starts at iteration 0
    import matplotlib.pyplot as plt

    fig = report_builder._fig_convergence(  # pylint: disable=protected-access
        types.SimpleNamespace(length_history=[60.0, 55.0, 52.5], metadata={}))
    xdata = list(fig.axes[0].lines[0].get_xdata())
    plt.close(fig)
    check(xdata[:1] == [0] and len(xdata) == 3, f"the convergence chart's first x is 0 ({xdata})")


#: a number with a decimal point (not a date or a version with two points)
_POINT = re.compile(r"(?<![\d.])\d+\.\d+(?![\d.])")
#: a number with a decimal comma (not a list "1, 2")
_COMMA = re.compile(r"(?<![\d,])\d+,\d+(?![\d,])")


def _decimal_points(html_text, allowed) -> list:
    """The numbers with a decimal point in the text of a report (styles and images left out;
    the texts ``allowed`` and version numbers taken out first)."""
    # the title table (its version) also when the fit added classes and attributes
    body = re.sub(r'<table class="titletable[^>]*>.*?</table>', "", html_text, flags=re.S)
    plain = _plain(body)
    for text in allowed:
        if text:
            plain = plain.replace(text, "")
    plain = re.sub(r"(Version|optigeos_v2) \d+(\.\d+)+", "", plain)
    return [plain[max(0, m.start() - 40):m.end() + 6] for m in _POINT.finditer(plain)]


# ---------------------------------------------------------------------------
# English
# ---------------------------------------------------------------------------
def _data_strings(project, states) -> list:
    """Texts of the project's data an English report shows as entered."""
    from gui.core import report_facts

    facts = report_facts.collect(project, states, {}, lang="en")
    out = [facts["meta"][key] for key in ("name", "customer", "address", "number")]
    bhe = facts["bhe"]
    out += [bhe["type_name"], bhe["fluid_name"], bhe["grout_name"]]
    out += [layer["material"] for layer in facts["ground"]["layers"]]
    summary = facts["loads"]["summary"]
    if summary is not None:
        out.append(summary.source_name)
    out += [str(v.get("name") or "") for v in project.get("versions") or []]
    return sorted({str(text) for text in out if text}, key=len, reverse=True)


def check_english():
    from backend import i18n as backend_i18n
    from gui.core import project_summary, report_builder, report_document, report_facts
    from gui.core import report_lang

    print("\nenglish (S5)", flush=True)
    s5_project, states, run, years, _vid = simulate_s5()
    project = copy.deepcopy(s5_project)

    def build(document, **kwargs):
        args = dict(array_index=1, array_name="EWS-Anlage 1", years=years, current=run,
                    language="en")
        args.update(kwargs)
        return report_document.build_html(project, states, args.pop("run", run),
                                          document=document, **args)

    t0 = time.perf_counter()
    bericht = build("bericht")
    kurz = build("kurzbericht")
    print(f"      English Bericht and Kurzbericht {time.perf_counter() - t0:.1f} s", flush=True)
    for anchor in ("Summary and design result", "Table 1:", "Figure 1:",
                   "Report on the geothermal design", "heat-transport velocity",
                   '<html lang="en">', "Page %1 of %2", "· Report · Version 1.0 · Draft"):
        check(anchor in bericht, f"English Bericht: '{anchor}'")
    check("Short report on the geothermal design" in kurz and "· Short report ·" in kurz,
          "English Kurzbericht: its title and the running footer")
    data = _data_strings(project, states)
    for name, text in (("Bericht", bericht), ("Kurzbericht", kurz)):
        plain = _plain(text)
        for value in data:
            plain = plain.replace(value, "")
        found = [word for word in GERMAN_ANCHORS if word in plain]
        check(not found, f"English {name}: no German anchor {found or ''}")
        words = sorted({plain[max(0, plain.index(w) - 30):plain.index(w) + 30].strip()
                        for w in GERMAN_WORDS if w in plain})
        if words:
            note(f"English {name}: German-looking words {words[:8]}")
        commas = [plain[max(0, m.start() - 30):m.end() + 6] for m in _COMMA.finditer(plain)]
        check(not commas, f"English {name}: numbers with a decimal point {commas[:3] or ''}")
    doc = _Doc(bericht)
    variants = doc.table(part="b8_variants")
    check(variants is not None and variants["header"][:2] == ["Parameter",
                                                              "Current results (recommended variant)"]
          and _row(variants, "Regime") is not None,
          f"English b8: {None if variants is None else variants['header']}")
    with report_lang.use("en"):
        texts_en = report_builder._fluid_texts()  # pylint: disable=protected-access
    with report_lang.use("de"):
        texts_de = report_builder._fluid_texts()  # pylint: disable=protected-access
    # batch P1 (V-09): the time axis in years as "[a]"
    check(texts_en["time"] == "Time [a]" and texts_en["outlet"] == "Borehole outlet"
          and texts_de["time"] == "Zeit [a]" and texts_de["outlet"] == "Sondenausgang",
          "_fluid_texts(): English under use('en'), German under use('de')")

    # groundwater (peaks_gw B6): the rows with and without a Darcy velocity q
    with_q = copy.deepcopy(states)
    sub = with_q["subsurface"]
    sub.update(gw_enabled=True, adv_velocity="9.998e-08", adv_darcy_velocity="5.79e-8")
    rows = {}
    for lang in ("de", "en"):
        for key, st in (("q", with_q), ("v", states)):
            facts = report_facts.collect(project, st, {}, years=years, lang=lang)
            with report_lang.use(lang):
                rows[(lang, key)] = report_document._geo_rows(facts)  # pylint: disable=protected-access
    de_q, en_q = rows[("de", "q")], rows[("en", "q")]
    de_v = rows[("de", "v")]
    check([r[0] for r in de_q][5:7] == ["Grundwasser: Wärmetransportgeschwindigkeit v",
                                        "Grundwasser: Darcy-Geschwindigkeit q (Eingabe)"]
          and de_q[5][3].startswith("berechnet aus q: v = 1,73 · q")
          and de_q[6][1] == "5,79·10⁻⁸" and de_q[6][3] == "Projektangabe",
          f"groundwater with q (German): {[r[:4] for r in de_q[5:7]]}")
    check([r[0] for r in en_q][5:7] == ["Groundwater: heat-transport velocity v",
                                        "Groundwater: Darcy velocity q (entered)"]
          and en_q[5][3].startswith("calculated from q: v = 1.73 · q")
          and en_q[6][3] == "project input",
          f"groundwater with q (English): {[r[:4] for r in en_q[5:7]]}")
    labels = [r[0] for r in de_v]
    check("Grundwasser: Wärmetransportgeschwindigkeit v" in labels
          and not any("Darcy" in label for label in labels)
          and not any("Abstandsgeschwindigkeit" in label for label in labels),
          "groundwater without q: the heat-transport label, no Darcy row")
    summary_q = [r.value for r in project_summary._untergrund(with_q["subsurface"]).rows  # noqa
                 if r.label == project_summary._t("Groundwater")]  # pylint: disable=protected-access
    summary_v = [r.value for r in project_summary._untergrund(states["subsurface"]).rows  # noqa
                 if r.label == project_summary._t("Groundwater")]  # pylint: disable=protected-access
    check(summary_q and "Darcy" in summary_q[0] and summary_v and "Darcy" not in summary_v[0],
          f"project overview: the groundwater row names the Darcy velocity only with q "
          f"({summary_q[:1]}, {summary_v[:1]})")

    # peaks on a coarse common time step (peaks_gw §3.5)
    sim = copy.copy(run["sim"])
    sim.metadata = dict(sim.metadata or {})
    sim.metadata["peak_step"] = {"step_h": 6, "max_shift_h": 3.0, "count": 2, "events": [[1, 2]]}
    stepped = dict(run, sim=sim)
    german = build("bericht", run=stepped, language="de", current=stepped)
    english = build("bericht", run=stepped, current=stepped)
    want_de = ("Spitzenlasten am Monatsanfang (Heizspitze Februar) liegen auf einem gemeinsamen "
               "6-h-Zeitschritt: Ihre Austrittstemperaturen sind Näherungen")
    want_en = ("Peaks at the start of a month (heating peak February) lie on a 6-h common time "
               "step: their outlet temperatures are approximate")
    part = german.split("Fluidtemperatur bei Spitzenlast", 1)[-1][:600]
    check(want_de in part and want_en in english and want_en not in bericht,
          "peaks on a 6-h common step: the note under 'Fluidtemperatur bei Spitzenlast' (German, "
          "English); none without")

    # run notes in the report's language
    message = _backend_message()
    neutral = backend_i18n.ui_text(message[0]) if message else None
    notes = {"setup": ([neutral] if neutral is not None else []), "run": ["Eine alte Notiz."]}
    noted = dict(run, sim_notes=notes)
    text = build("bericht", run=noted, current=noted,
                 parts=["b1_summary", "b_annex", "a_protocol", "b1_result", "b9_results",
                        "b9_fluid", "k4_fluid"])
    check("Notes of the calculation" in text and "Eine alte Notiz." in text
          and "Some notes are given in the language the calculation ran in." in text
          and (neutral is None or message[0] in text),
          "English protocol: a language-neutral note in English, a plain note as stored and "
          "the line that says so")
    if neutral is not None:
        german = build("bericht", run=noted, current=noted, language="de",
                       parts=["b1_summary", "b_annex", "a_protocol", "b1_result", "b9_results",
                              "b9_fluid", "k4_fluid"])
        check(message[1] in german and "Einige Hinweise stehen in der Sprache" in german,
              "German protocol: the same note in German")


# ---------------------------------------------------------------------------
# joint run (S3_multi_length)
# ---------------------------------------------------------------------------
def simulate_s3():
    """``(project, run)``: S3_multi_length run once as the project window caches a joint
    run (one entry per system, the flat keys the first optimized system)."""
    if "s3" in _STATE:
        return _STATE["s3"]
    _app()
    import run_checks as rc

    from backend.services.multi_system_service import run_multi
    from gui.core import gui_adapter, run_cache
    from gui.widgets import run_notes_ui

    project = rc._load_project(os.path.join(ROOT, "test", "stage_checks", "S3_multi_length.optigeos"))
    plants = rc._run_plants(project)  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    t0 = time.perf_counter()
    result = run_multi(cfg)
    print(f"      S3_multi_length run in {time.perf_counter() - t0:.1f} s", flush=True)
    run = run_cache.new_run("multi_optimization", inputs=run_cache.copy_inputs(project))
    split = gui_adapter.split_multi_result(result)
    for index, entry in split.items():
        entry["array_states"] = run_cache.plant_states(run, index)
        entry["array_name"] = entry.get("name")
    run["plants"] = split
    notes = run_notes_ui.notes_of(cfg, result)
    run.update(sim_notes=notes, opt_notes=notes)
    first = next((i for i, e in split.items() if e.get("opt") is not None), next(iter(split)))
    entry = split[first]
    run.update(sim=entry.get("sim"), opt=entry.get("opt"), array_index=first,
               array_name=entry.get("array_name"), array_states=entry.get("array_states"))
    _STATE["s3"] = (project, run)
    return _STATE["s3"]


def _systems(run, indices):
    """The :class:`ReportSystem` s of ``indices``: each system's inputs as the run read them
    (with the shared subsurface, as the report window gives them) and its years."""
    from gui.core import project as project_mod
    from gui.core import report_facts, run_cache

    out = []
    shared = project_mod.shared_subsurface(run.get("inputs"))
    for index in indices:
        states = dict(run_cache.plant_states(run, index) or {})
        if shared:
            states["subsurface"] = project_mod.plant_subsurface(shared, states.get("subsurface"))
        out.append(report_facts.ReportSystem(index, states, run_cache.plant_years(run, index)))
    return out


def check_joint():
    from gui.core import report_document, report_facts, report_print
    from gui.core.report_facts import run_view

    print("\njoint (S3_multi_length)", flush=True)
    project, run = simulate_s3()
    check(report_facts.run_systems(run) == [(1, "opt"), (2, "sim")]
          and report_facts.default_systems(run) == [1],
          f"default systems [1] ({report_facts.run_systems(run)})")
    check(report_facts.resolve_systems(run, [2, 5]) == [2]
          and report_facts.resolve_systems(run, [7]) == [1]
          and report_facts.resolve_systems(run, None) == [1],
          "resolve_systems: the stored systems of the run, else the default")
    view = run_view(run, 2)
    check(view is not None and view["sim"] is run["plants"][2]["sim"] and view["array_index"] == 2
          and view["opt"] is None and run_view(run, 3) is None,
          "run_view: system 2's results as the flat keys; None for a system not in the run")

    def build(document, indices, language="de"):
        t0 = time.perf_counter()
        html = report_document.build_html(project, None, run, document=document, current=run,
                                          systems=_systems(run, indices), language=language)
        print(f"      {document} {indices} {language}: {time.perf_counter() - t0:.1f} s "
              f"({len(html) // 1024} KB)", flush=True)
        return html

    facts2 = report_facts.collect(project, _systems(run, [2])[0].states, run_view(run, 2),
                                  array_index=2, lang="de")
    temps = (f"{report_facts.de(facts2['result']['t_min'], 2)} / "
             f"{report_facts.de(facts2['result']['t_max'], 2)}")
    one = build("bericht", [1])
    doc = _Doc(one)
    systems = doc.table("EWS-Anlagen im Projekt")
    row = _row(systems, "EWS-Anlage 2")
    check(row is not None and row[1] == "Nachbaranlage" and row[2] == "Simulation (gemeinsam)"
          and row[3] == "8 × 100 m" and row[5] == temps,
          f"systems [1]: the systems table names EWS-Anlage 2 as 'Nachbaranlage' ({row}; T {temps})")
    check(temps == "7,79 / 24,97", f"system 2's outlet {temps} (design: 7,79 / 24,97)")
    check("Gemeinsam berechnete Nachbaranlage(n), nicht im Einzelnen berichtet: EWS-Anlage 2 "
          "(Simulation, 8 × 100 m, Fluidtemperatur am Sondenausgang" in one,
          "systems [1]: the summary names the neighbouring system with its key data")
    check("Die EWS-Anlagen 1 und 2 wurden gemeinsam in einem Modell berechnet" in one,
          "systems [1]: the method chapter's joint sentence")
    result = doc.table(part="b1_result")
    check(result is not None and len(result["header"]) == 2, "systems [1]: one value column")

    both = build("bericht", [1, 2])
    doc = _Doc(both)
    result = doc.table(part="b1_result")
    check(result is not None and result["header"] == ["Kenngröße", "EWS-Anlage 1", "EWS-Anlage 2"]
          and len(result["rows"]) == 11,
          f"systems [1, 2]: the result block has 3 columns ({None if result is None else result['header']})")
    check("<h3>EWS-Anlage 1</h3>" in both and "<h3>EWS-Anlage 2</h3>" in both
          and '<tr class="group">' in both,
          "systems [1, 2]: an <h3> per system and group rows")
    check("(konvergiert)" in both and "converged)" not in both,
          "systems [1, 2]: the state of the optimization in German")
    second = doc.table("Untersuchte Varianten – EWS-Anlage 2")
    count = _row(second, "Sonden")
    check(count is not None and count[1] == "8",
          f"systems [1, 2]: system 2's variant has 8 BHEs ({count})")
    check(doc.table("Untersuchte Varianten – EWS-Anlage 1") is not None,
          "systems [1, 2]: one variant table per system")
    check('<p class="vsys"><b>' in both and "Alle EWS-Anlagen" in both,
          "systems [1, 2]: the validity box per system")
    check(not [t["caption"] for t in doc.tables if not t["fit"]],
          "systems [1, 2]: every table is fitted")
    check("Gemeinsam berechnete Nachbaranlage" not in both,
          "systems [1, 2]: no neighbouring system left to name")
    english = build("bericht", [1, 2], "en")
    check("(converged)" in english and "BHE system 2" in english
          and "Variants examined – BHE system 2" in english and "EWS-Anlage" not in english,
          "systems [1, 2] in English: '(converged)', the systems named 'BHE system n'")
    kurz = build("kurzbericht", [1, 2])
    kdoc = _Doc(kurz)
    proof = kdoc.table("Nachweis")
    check(proof is not None and proof["header"][0] == "EWS-Anlage" and len(proof["rows"]) == 2,
          "Kurzbericht [1, 2]: the proof has one row per system")
    path = os.path.join(TMP, "kurzbericht_s3.pdf")
    try:
        report_print.write_pdf(path, kurz)
    except RuntimeError as exc:
        note(f"PDF printing not available ({exc}): the page count of two systems is skipped")
        return
    pages = _pdf_pages(path)
    check(pages <= 6, f"Kurzbericht of two systems: {pages} PDF pages (≤ 6, target 3-5)")
    if pages == 6:
        note("the Kurzbericht of two systems has 6 pages (target 3-5)")


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def _pdf_pages(path) -> int:
    try:
        from PySide6.QtPdf import QPdfDocument

        document = QPdfDocument(None)
        document.load(path)
        return document.pageCount()
    except ImportError:
        return len(re.findall(rb"/Type\s*/Page[^s]", open(path, "rb").read()))


def check_pdf():
    from gui.core import report_print

    print("\npdf", flush=True)
    if "kurz" not in _STATE:
        from gui.core import report_document

        project, states, run, years, _vid = simulate_s5()
        _STATE["kurz"] = report_document.build_html(
            copy.deepcopy(project), states, run, document="kurzbericht", array_index=1,
            years=years, current=run)
    path = os.path.join(TMP, "kurzbericht.pdf")
    try:
        report_print.write_pdf(path, _STATE["kurz"])
    except RuntimeError as exc:
        print(f"note  PDF printing not available ({exc}): page count skipped")
        return
    pages = _pdf_pages(path)
    check(3 <= pages <= 5, f"Kurzbericht PDF: {pages} pages (3-5)")
    try:
        from pypdf import PdfReader
    except ImportError:
        note("pypdf is not installed: the page numbers are not read")
        return
    reader = PdfReader(path)
    texts = [page.extract_text() or "" for page in reader.pages]
    width = float(reader.pages[0].mediabox.width) * 25.4 / 72.0
    check(f"Seite 1 von {pages}" in texts[0] and f"Seite {pages} von {pages}" in texts[-1]
          and abs(width - 210.0) < 0.5,
          f"Kurzbericht PDF: A4 ({width:.1f} mm wide), 'Seite n von {pages}' on the pages")


# ---------------------------------------------------------------------------
# the report window
# ---------------------------------------------------------------------------
def _project_window(app):
    from gui.core import compute_bridge
    import gui.windows.project_window as project_window

    project_window.ComputeBridge = functools.partial(compute_bridge.ComputeBridge,
                                                     run_dir=os.path.join(TMP, "runs"))
    return project_window


def _close(app, pw):
    pw._reset_project_state()  # pylint: disable=protected-access
    pw._closing_confirmed = True  # pylint: disable=protected-access  # no closing question
    pw.close()
    app.processEvents()


def _wait(app, condition, timeout_s):
    end = time.perf_counter() + timeout_s
    while time.perf_counter() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def check_window():
    from PySide6.QtWidgets import QDialog

    from gui.core import report_outline
    from gui.dialogs import report_dialog

    print("\nwindow (S5)", flush=True)
    app = _app()
    project, _states, run, _years, _vid = simulate_s5()
    project_window = _project_window(app)
    pw = project_window.ProjectWindow(copy.deepcopy(project), None)
    pw.resize(1400, 900)
    app.processEvents()
    try:
        pw._show_run(run)  # pylint: disable=protected-access
        dlg = report_dialog.ReportDialog(pw)
        dlg.resize(1400, 900)
        dlg.show()
        app.processEvents()
        tree = dlg.chapter_tree
        check(dlg.current_document() == "bericht" and tree.topLevelItemCount() == 12,
              f"window: the Bericht's tree has 12 chapters ({tree.topLevelItemCount()})")
        check(dlg.part_locked("b1_result") and dlg.part_locked("b9_results") and not dlg.part_locked("b2_basis"),
              "window: required parts are locked, optional ones are not")
        locked = [i for i in dlg._tree_items() if i.data(0, report_dialog._KEY_ROLE) == "b1_summary"][0]  # noqa
        check(locked.toolTip(0) == "Required by the report structure.", "window: the tooltip of a locked part")
        check(not dlg.set_part("b1_result", False), "window: a locked part cannot be unticked")
        check(dlg.set_part("b3_site", False), "window: an optional chapter can be unticked")
        child = [i for i in dlg._tree_items() if i.data(0, report_dialog._KEY_ROLE) == "b3_site_plan"][0]  # noqa
        stored = pw.project.get("report", {}).get("parts", {}).get("bericht") or []
        check(child.isDisabled() and "b3_site" not in stored and "b3_site" not in dlg.chosen_parts(),
              "window: unticking a chapter greys its figures and is stored")
        dlg.set_part("b3_site", True)
        dlg.set_document("kurzbericht")
        app.processEvents()
        keys = [tree.topLevelItem(i).data(0, report_dialog._KEY_ROLE) for i in range(tree.topLevelItemCount())]  # noqa
        check(keys == [c.key for c in report_outline.chapters("kurzbericht")]
              and pw.project["report"]["document"] == "kurzbericht",
              f"window: switching to the Kurzbericht changes the tree and is stored ({keys})")
        label = report_outline.file_label("kurzbericht", dlg.current_language())
        check(dlg.default_file_name().endswith(f"_{label}_" + time.strftime("%Y-%m-%d")),
              f"window: file name {dlg.default_file_name()}")

        def fake_exec(details_dialog):
            details_dialog.lines["company"].setText("Musterplanung GmbH")
            details_dialog.texts["task"].setPlainText("Heizen und Kühlen eines Bürogebäudes.")
            details_dialog._add_row(details_dialog.tbl_points, ["TRT durchführen", "Bauherr", "Q1"])  # noqa
            return QDialog.DialogCode.Accepted

        original = report_dialog.ReportDetailsDialog.exec
        report_dialog.ReportDetailsDialog.exec = fake_exec
        try:
            dlg.open_report_details()
        finally:
            report_dialog.ReportDetailsDialog.exec = original
        report = pw.project.get("report") or {}
        details = report.get("details") or {}
        check(details.get("company") == "Musterplanung GmbH"
              and details.get("open_points") == [{"point": "TRT durchführen", "responsible": "Bauherr", "due": "Q1"}]
              and report.get("document") == "kurzbericht" and "parts" in report,
              "window: OK in the report details stores them and keeps the other keys")
        check("texts missing" in dlg.lbl_details.text() and "Draft" in dlg.lbl_details.text(),
              f"window: details line '{dlg.lbl_details.text()}'")
        vid = pw.project["versions"][0]["id"]
        dlg.cmb_version.setCurrentIndex(dlg.cmb_version.findData(vid))
        app.processEvents()
        check(pw.project["report"].get("recommended") == vid
              and pw.project["report"]["details"]["company"] == "Musterplanung GmbH",
              "window: choosing the scenario stores report.recommended")
        check("„Variante B“" in dlg._html or "“Variante B”" in dlg._html,
              "window: the preview recommends the scenario")
        dlg.done(0)
        dlg.deleteLater()
        app.processEvents()
    finally:
        _close(app, pw)

    from gui.core.report_builder import _correction_parts

    text = " ".join(_correction_parts({"status": "lengthened", "basis": ["soil"], "from": 104.0,
                                       "to": 110.0, "step": 1.0}))
    check("Längenkorrektur" in text, "report_builder._correction_parts still imports and writes")


def check_window_joint():
    from PySide6.QtWidgets import QCheckBox

    from gui.core import report_outline
    from gui.dialogs import report_dialog

    print("\nwindow (S3_multi_length, two systems)", flush=True)
    app = _app()
    project, run = simulate_s3()
    project_window = _project_window(app)
    pw = project_window.ProjectWindow(copy.deepcopy(project), None)
    pw.resize(1400, 900)
    app.processEvents()
    try:
        pw._show_run(run)  # pylint: disable=protected-access
        dlg = report_dialog.ReportDialog(pw)
        dlg.resize(1400, 900)
        dlg.show()
        app.processEvents()
        boxes = [box for box in dlg.findChildren(QCheckBox)
                 if box.text().endswith((" · optimized", " · simulated", " · optimiert",
                                         " · simuliert"))]
        first = [box for box in boxes if box.text().endswith((" · optimized", " · optimiert"))]
        check(len(boxes) == 2 and first and first[0].isChecked() and not first[0].isEnabled()
              and dlg.reported_systems() == [1],
              f"window: two system boxes, box 1 ticked and locked ({[b.text() for b in boxes]})")
        check(not dlg.set_system(1, False) and dlg.reported_systems() == [1],
              "window: the only ticked system cannot be unticked")
        dlg.set_system(2, True)
        app.processEvents()
        check(dlg.reported_systems() == [1, 2] and pw.project["report"].get("systems") == [1, 2],
              f"window: ticking system 2 stores [1, 2] ({pw.project['report'].get('systems')})")
        dlg.set_language("en")
        app.processEvents()
        label = report_outline.file_label(dlg.current_document(), "en")
        check(dlg.current_language() == "en" and pw.project["report"].get("language") == "en"
              and dlg.default_file_name().endswith(f"_{label}_" + time.strftime("%Y-%m-%d")),
              f"window: English stores 'en' and names the file ({dlg.default_file_name()})")
        dlg.refresh_preview()
        ready = _wait(app, lambda: dlg.preview_ready() and dlg.preview_pages() > 0, 120)
        size = len((dlg._html or "").encode("utf-8"))
        check(ready and size > 1_500_000 and "BHE system 2" in dlg._html and dlg.preview_pdf(),
              f"window: the preview of two systems is printed ({size / 1e6:.1f} MB of HTML, "
              f"{dlg.preview_pages()} pages)")
        dlg.done(0)
        dlg.deleteLater()
        app.processEvents()
    finally:
        _close(app, pw)


# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--part", default=",".join(PARTS),
                        help="comma-separated parts: " + ", ".join(PARTS))
    args = parser.parse_args()
    parts = [part.strip() for part in args.part.split(",") if part.strip()]
    unknown = [part for part in parts if part not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}; known: {', '.join(PARTS)}")
        return 2
    t0 = time.perf_counter()
    try:
        steps = {
            "outline": check_outline,
            "settings": check_settings,
            "calls": check_one_line_calls,
            "lang": check_lang,
            "texts": check_texts,
            "documents": check_documents,
            "english": check_english,
            "joint": check_joint,
            "pdf": check_pdf,
            "window": lambda: (check_window(), check_window_joint()),
        }
        for part in PARTS:
            if part in parts:
                started = time.perf_counter()
                steps[part]()
                print(f"      part {part}: {time.perf_counter() - started:.0f} s", flush=True)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{time.perf_counter() - t0:.0f} s")
    if FAILED:
        print(f"{len(FAILED)} check(s) failed:")
        for what in FAILED:
            print(f"  - {what}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
