# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The language of a report document (batch T3): German or English, chosen per project.

Every text of the report documents is an inline pair ``T("Deutsch", "English")``
(:func:`T`): the German stays exactly as before and both languages are read side by side.
The language is active for one build only (:func:`use`, a context variable that nests);
outside a build it is German (:data:`DEFAULT`), so code and checks that write report texts
without choosing a language keep the German report.  Numbers (:func:`num`: decimal comma
in German, decimal point in English, no thousands separator), dates (:func:`date`,
:func:`datetime_text`: "25.11.2026" / ISO "2026-11-25"), months, quotes and system names
follow the active language.

The stored choice is ``project["report"]["language"]`` ("de" / "en"; None: follow the
language of the program, :func:`effective`).  Run notes stored language-neutral
(``backend.i18n.UiText``) are shown in the report language (:func:`note`); a note stored
as plain text (a run saved before T3, a SciPy message) stays as it was written.

Batch P1: a system is named by its own name when the project stores one
(:func:`system_name` with the project, V-18), and every fluid temperature checked against
the limits is named by the point the limits apply to (:func:`fluid_label`,
:func:`fluid_short`, :func:`fluid_point`, :func:`fluid_in_text`: the report's words of
``backend.models.fluid_reference``, B-07b / OW-01).

Qt-free: Qt is imported lazily, only by :func:`effective` without a ``ui`` language, by
:func:`note` for a language-neutral note and by :func:`system_name` with a project.
"""

from __future__ import annotations

import contextlib
import contextvars
import datetime as _dt
import math

#: the languages a report can be written in
LANGUAGES = ("de", "en")
#: the language outside a build (and of a report without a choice when nothing else is known)
DEFAULT = "de"
#: the names of the languages as the report window shows them (never translated)
LABELS = {"de": "Deutsch", "en": "English"}

_ACTIVE = contextvars.ContextVar("optigeos_report_language", default=DEFAULT)
_SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")

_MONTHS = {
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
           "September", "Oktober", "November", "Dezember"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
}
#: the short month names of the charts (German as the app's translation of "ReportBuilder")
_MONTHS_SHORT = {
    "de": ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"),
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
}
#: the states of an optimization (``run_cache._opt_state`` keys)
_OPT_STATES = {
    "converged": ("konvergiert", "converged"),
    "not converged": ("nicht konvergiert", "not converged"),
    "limits": ("Grenzwerte überschritten", "limits exceeded"),
    "pending": ("Simulation der Endanordnung läuft", "final layout being simulated"),
    "cancelled": ("abgebrochen", "cancelled"),
}
#: the stored optimization goals (German keys) in English; German shows the key itself
_GOALS_EN = {
    "Länge (nur Tiefe)": "length (depth only)",
    "Systemdesign (Lage + Tiefe)": "system design (position + depth)",
    "Reservoir (Lage, Tiefe)": "system design (position + depth)",
    "max. Deckungsgrad": "max. coverage",
    "Kosten": "costs",
}


# ---------------------------------------------------------------------------
# the language
# ---------------------------------------------------------------------------
def normalize(code) -> str | None:
    """"de" or "en" for a language code ("de", "DE", "de_DE", "en-GB", "English", …);
    None for a blank value or another language."""
    text = str(code or "").strip().lower().replace("_", "-")
    if not text:
        return None
    if text.startswith("de"):
        return "de"
    if text.startswith("en"):
        return "en"
    return None


def effective(stored, ui=None) -> str:
    """The language a report is written in: the project's ``stored`` choice, else the
    language of the program (``ui``; None: read from the settings)."""
    chosen = normalize(stored)
    if chosen is not None:
        return chosen
    if ui is None:
        try:
            from gui.core import i18n, settings  # lazy: the settings need the app's store

            ui = i18n.normalize(settings.get("language"))
        except Exception:  # no settings store (a script): the default
            ui = None
    return normalize(ui) or DEFAULT


@contextlib.contextmanager
def use(code):
    """Write the texts of one build in ``code`` (nests; an unknown code is German)."""
    token = _ACTIVE.set(normalize(code) or DEFAULT)
    try:
        yield _ACTIVE.get()
    finally:
        _ACTIVE.reset(token)


def code() -> str:
    """The active report language ("de" outside a build)."""
    return _ACTIVE.get()


def english() -> bool:
    """The active report language is English."""
    return _ACTIVE.get() == "en"


def T(de, en):  # noqa: N802  # pylint: disable=invalid-name  # the short name of every pair
    """The text of the pair in the active language (also a pair of tables: a list of
    headers, a dict of names)."""
    return en if _ACTIVE.get() == "en" else de


# ---------------------------------------------------------------------------
# numbers, dates, names
# ---------------------------------------------------------------------------
def decimal() -> str:
    """The decimal sign of the active language ("," German, "." English)."""
    return "." if _ACTIVE.get() == "en" else ","


def num(value, digits=None, unit="") -> str:
    """``value`` with the decimal sign of the active language: ``digits`` decimals (None:
    as short as ``:g``), the ``unit`` after a space; "–" for None or a value that is not a
    finite number.  A small value (|x| < 1e-3, e.g. a groundwater velocity) is written as a
    power of ten ("1,5·10⁻⁷" / "1.5·10⁻⁷")."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "–"
    if not math.isfinite(number):
        return "–"
    sign = decimal()
    if digits is None and number != 0.0 and abs(number) < 1e-3:
        mantissa, exponent = f"{number:.3e}".split("e")
        power = str(int(exponent)).translate(_SUPERSCRIPT)
        mantissa = f"{float(mantissa):g}".replace(".", sign)
        text = f"10{power}" if mantissa == "1" else f"{mantissa}·10{power}"
        return f"{text} {unit}" if unit else text
    text = f"{number:g}" if digits is None else f"{number:.{int(digits)}f}"
    if text in ("-0", "-0.0", "-0.00", "-0.000"):
        text = text[1:]
    text = text.replace(".", sign)
    return f"{text} {unit}" if unit else text


def _moment(value):
    """``value`` (a date, a datetime or an ISO text) as a date or datetime; None when it
    cannot be read."""
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return _dt.datetime.fromisoformat(text)
    except ValueError:
        pass
    try:
        return _dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def date(value) -> str | None:
    """A date (a date, a datetime or an ISO text) as "25.11.2026" (German) or
    "2026-11-25" (English); None when it cannot be read."""
    moment = _moment(value)
    if moment is None:
        return None
    return moment.strftime("%Y-%m-%d" if english() else "%d.%m.%Y")


def datetime_text(moment) -> str | None:
    """A time (a datetime or an ISO text, shown as it is) as "25.11.2026 14:30" (German) or
    "2026-11-25 14:30" (English); a date alone without the time; None when it cannot be
    read."""
    value = _moment(moment)
    if value is None:
        return None
    if not isinstance(value, _dt.datetime):
        return date(value)
    return value.strftime("%Y-%m-%d %H:%M" if english() else "%d.%m.%Y %H:%M")


def month(m) -> str:
    """The name of month ``m`` (1 … 12; "–" otherwise)."""
    try:
        index = int(m)
    except (TypeError, ValueError):
        return "–"
    return _MONTHS[code()][index - 1] if 1 <= index <= 12 else "–"


def month_short(m) -> str:
    """The short name of month ``m`` (Mär/Mar, Mai/May, Okt/Oct, Dez/Dec; "–" otherwise)."""
    try:
        index = int(m)
    except (TypeError, ValueError):
        return "–"
    return _MONTHS_SHORT[code()][index - 1] if 1 <= index <= 12 else "–"


def quote(text) -> str:
    """``text`` in quotation marks: „…“ in German, “…” in English."""
    text = "" if text is None else str(text)
    return f"“{text}”" if english() else f"„{text}“"


def system_name(index, project=None) -> str:
    """The name of BHE system ``index``: "EWS-Anlage n" / "BHE system n"; with ``project``
    the own name the project stores for it (batch P1, V-18:
    ``gui.core.system_names.stored_name``, the same in both languages), else that name."""
    if project is not None:
        try:
            from gui.core import system_names  # pylint: disable=import-outside-toplevel  # lazy: it needs Qt for its default names

            own = system_names.stored_name(project, index)
        except Exception:  # pylint: disable=broad-exception-caught  # a name must never break a report: the default name
            own = None
        if own:
            return own
    return T(f"EWS-Anlage {index}", f"BHE system {index}")


# ---------------------------------------------------------------------------
# where the fluid limits apply (batch P1, OW-01 / B-07b)
# ---------------------------------------------------------------------------
#: the points the fluid limits can apply to (``backend.models.fluid_reference.REFERENCES``)
FLUID_REFERENCES = ("outlet", "inlet", "mean")
#: the report's words of ``fluid_reference.label`` (kind "min" / "max" / "plain"; the English
#: is that module's source text, the German the proposal of its translation), and "range" /
#: "permitted" for the min. / max. pair and the permitted range
_FLUID_LABELS = {
    "outlet": {
        "min": ("Min. Fluidtemperatur am Sondenausgang (Wärmepumpeneingang)",
                "Min. fluid temperature at the BHE outlet (heat pump inlet)"),
        "max": ("Max. Fluidtemperatur am Sondenausgang (Wärmepumpeneingang)",
                "Max. fluid temperature at the BHE outlet (heat pump inlet)"),
        "plain": ("Fluidtemperatur am Sondenausgang (Wärmepumpeneingang)",
                  "Fluid temperature at the BHE outlet (heat pump inlet)"),
        "range": ("Min. / max. Fluidtemperatur am Sondenausgang (Wärmepumpeneingang)",
                  "Min. / max. fluid temperature at the BHE outlet (heat pump inlet)"),
        "permitted": ("Zulässige Fluidtemperatur am Sondenausgang (Wärmepumpeneingang)",
                      "Permitted fluid temperature at the BHE outlet (heat pump inlet)"),
    },
    "inlet": {
        "min": ("Min. Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)",
                "Min. fluid temperature at the BHE inlet (heat pump outlet)"),
        "max": ("Max. Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)",
                "Max. fluid temperature at the BHE inlet (heat pump outlet)"),
        "plain": ("Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)",
                  "Fluid temperature at the BHE inlet (heat pump outlet)"),
        "range": ("Min. / max. Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)",
                  "Min. / max. fluid temperature at the BHE inlet (heat pump outlet)"),
        "permitted": ("Zulässige Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)",
                      "Permitted fluid temperature at the BHE inlet (heat pump outlet)"),
    },
    "mean": {
        "min": ("Min. mittlere Fluidtemperatur", "Min. mean fluid temperature"),
        "max": ("Max. mittlere Fluidtemperatur", "Max. mean fluid temperature"),
        "plain": ("Mittlere Fluidtemperatur", "Mean fluid temperature"),
        "range": ("Min. / max. mittlere Fluidtemperatur", "Min. / max. mean fluid temperature"),
        "permitted": ("Zulässige mittlere Fluidtemperatur", "Permitted mean fluid temperature"),
    },
}
#: ``fluid_reference.short``: the point in a legend or a violation
_FLUID_SHORT = {
    "outlet": ("Sondenausgang", "BHE outlet"),
    "inlet": ("Sondeneingang", "BHE inlet"),
    "mean": ("mittlere Fluidtemperatur", "mean fluid"),
}
#: ``fluid_reference.point``: the point as a choice ("Limits apply to: …")
_FLUID_POINTS = {
    "outlet": ("Sondenausgang (Wärmepumpeneingang)", "BHE outlet (heat pump inlet)"),
    "inlet": ("Sondeneingang (Wärmepumpenausgang)", "BHE inlet (heat pump outlet)"),
    "mean": ("Mittlere Fluidtemperatur", "Mean fluid temperature"),
}
#: the temperature inside a sentence ("lies between …"), without an article
_FLUID_IN_TEXT = {
    "outlet": ("Fluidtemperatur am Sondenausgang", "fluid temperature at the BHE outlet"),
    "inlet": ("Fluidtemperatur am Sondeneingang", "fluid temperature at the BHE inlet"),
    "mean": ("mittlere Fluidtemperatur", "mean fluid temperature"),
}


def fluid_reference_of(ref) -> str:
    """``ref`` as one of :data:`FLUID_REFERENCES` (None or an unknown value: "outlet", as
    ``backend.models.fluid_reference.normalise``)."""
    text = ref.strip().lower() if isinstance(ref, str) else ""
    return text if text in FLUID_REFERENCES else "outlet"


def fluid_label(ref, kind: str = "plain", peaks: bool = False) -> str:
    """The label of the fluid temperature the limits apply to, in the report's language
    (``backend.models.fluid_reference.label``; ``kind`` "min", "max", "plain", or "range" /
    "permitted" for the min. / max. pair and the permitted range).  ``peaks``: " (mit
    Spitzenlasten)" / " (incl. peak loads)" appended."""
    pair = _FLUID_LABELS[fluid_reference_of(ref)].get(kind)
    if pair is None:
        raise ValueError(f"report_lang.fluid_label: unknown kind {kind!r}")
    text = T(*pair)
    if peaks:
        text += T(" (mit Spitzenlasten)", " (incl. peak loads)")
    return text


def fluid_short(ref) -> str:
    """The short name of the point: "Sondenausgang" / "BHE outlet", … (legends, notes)."""
    return T(*_FLUID_SHORT[fluid_reference_of(ref)])


def fluid_point(ref) -> str:
    """The point as the limits table names it: "Sondenausgang (Wärmepumpeneingang)" / "BHE
    outlet (heat pump inlet)", …"""
    return T(*_FLUID_POINTS[fluid_reference_of(ref)])


def fluid_in_text(ref) -> str:
    """The temperature inside a sentence: "Fluidtemperatur am Sondenausgang" / "fluid
    temperature at the BHE outlet", "mittlere Fluidtemperatur" / "mean fluid temperature"."""
    return T(*_FLUID_IN_TEXT[fluid_reference_of(ref)])


def goal_text(key) -> str:
    """A stored optimization goal (a German key): the key itself in German, its English
    name in English (an unknown key as it is)."""
    text = "" if key is None else str(key)
    if not english():
        return text
    return _GOALS_EN.get(text.strip(), text)


def opt_state_text(key) -> str:
    """The state of an optimization (``run_cache._opt_state``: "converged", "not converged",
    "limits", "pending", "cancelled") in the active language (another key as it is)."""
    pair = _OPT_STATES.get(str(key)) if key is not None else None
    if pair is None:
        return "" if key is None else str(key)
    return T(*pair)


def note(text) -> tuple:
    """``(text, translated)`` of a run note or message in the report language: a note stored
    language-neutral (``backend.i18n.UiText`` with its node, or the stored node itself) is
    rendered in the active language (``gui.core.i18n.note_text``) and ``translated`` is True;
    a plain text (a run saved before T3, a SciPy message) stays as it was written and
    ``translated`` is False (the protocol then says that some notes are in the language
    the calculation ran in)."""
    if text is None:
        return "", False
    neutral = isinstance(text, dict)
    if not neutral:
        try:
            from backend.i18n import UiText
        except ImportError:  # an older backend: every note is plain text
            UiText = None  # noqa: N806
        neutral = (UiText is not None and isinstance(text, UiText)
                   and getattr(text, "node", None) is not None)
    if not neutral:
        return str(text), False
    try:
        from gui.core.i18n import note_text

        return str(note_text(text, code())), True
    except Exception:  # a note must never break a report: the text as stored
        return str(text) if not isinstance(text, dict) else str(text.get("t", "")), False


__all__ = [
    "LANGUAGES",
    "DEFAULT",
    "LABELS",
    "normalize",
    "effective",
    "use",
    "code",
    "english",
    "T",
    "decimal",
    "num",
    "date",
    "datetime_text",
    "month",
    "month_short",
    "quote",
    "system_name",
    "FLUID_REFERENCES",
    "fluid_reference_of",
    "fluid_label",
    "fluid_short",
    "fluid_point",
    "fluid_in_text",
    "goal_text",
    "opt_state_text",
    "note",
]
