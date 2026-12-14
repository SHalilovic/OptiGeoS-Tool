# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""One number parser for the GUI (batch P1, ROB-16): every form field, table cell and
stored text is read by :func:`parse_number`, so the forms, the project summary, the cards of
a system page and the run set-up (``gui_adapter``) agree on what is a number.

Accepted: a decimal comma or a decimal point ("2,0" is 2.0, "1.5", "1." and ",5" too), an
exponent ("1,5e-7", "2E3"), a leading "+" or "-", the Unicode minus (U+2212), and white space
around the text (spaces, tabs, the no-break space U+00A0 and its narrow form U+202F).  An
``int`` or ``float`` passes through as its value (a numpy number too).

Refused ("invalid"): ``bool``, NaN and infinite values ("nan", "inf", "1e999"), "_" ("1_000",
which Python's ``float`` reads), letters and units ("2 W/mK", "90°", "1abc"), white space
inside the text ("1 000", "0, 0"), more than one separator ("1.234,5", "1,2,3") and
anything else that is not one number ("[0,0]").  A blank text or None is "empty".

:data:`JS_NUMBER_REGEX` is the same rule as a JavaScript regular expression for the map
page of the System configuration (``slParse``, unit U11): JavaScript first trims the text
(``String.prototype.trim`` removes the same white space) and replaces U+2212 by "-", then
tests the pattern and reads the number with the comma replaced by a point.
:data:`NUMBER_PATTERN` is its Python twin (the very same pattern string).

Qt-free and without imports from the app.  Note: the module name shadows the standard
library's ``numbers`` only for a script started from inside ``gui/core`` (none is).
"""

from __future__ import annotations

import math
import re
from typing import Optional

#: status of :func:`parse_number`: a number
OK = ""
#: status of :func:`parse_number`: blank text or None
EMPTY = "empty"
#: status of :func:`parse_number`: not one finite number
INVALID = "invalid"

#: the pattern of a number the GUI accepts, after the surrounding white space is removed and
#: the Unicode minus is replaced by "-": an optional sign, digits with one decimal comma or
#: point (or a comma / point followed by digits), an optional exponent.  ASCII digits only
#: ([0-9], not \d) and ^ / $ anchors, so the string means the same in JavaScript and Python.
JS_NUMBER_REGEX = r"^[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?$"

#: the Python twin of :data:`JS_NUMBER_REGEX` (used with ``fullmatch``)
NUMBER_PATTERN = re.compile(JS_NUMBER_REGEX)

_UNICODE_MINUS = "\u2212"
# removed around a text besides str.strip()'s white space (JavaScript's trim removes it too)
_BYTE_ORDER_MARK = "\ufeff"


def _from_number(value) -> tuple[Optional[float], str]:
    """``parse_number`` of an int, float or numpy number."""
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return None, INVALID
    return (number, OK) if math.isfinite(number) else (None, INVALID)


def _is_bool(value) -> bool:
    """A Python or numpy bool (a tick is never a number)."""
    if isinstance(value, bool):
        return True
    dtype = getattr(value, "dtype", None)
    return dtype is not None and getattr(dtype, "kind", "") == "b"


def clean_text(text: str) -> str:
    """``text`` as the pattern is tested on: white space around it removed (no-break spaces
    and a byte order mark too) and the Unicode minus replaced by "-"."""
    return str(text).strip().strip(_BYTE_ORDER_MARK).strip().replace(_UNICODE_MINUS, "-")


def parse_number(value) -> tuple[Optional[float], str]:
    """``(number, status)`` of a field value: status ``""`` (a finite number), ``"empty"``
    (None or blank text; number None) or ``"invalid"`` (number None).  See the module
    doc for what is accepted."""
    if value is None:
        return None, EMPTY
    if _is_bool(value):
        return None, INVALID
    if isinstance(value, (int, float)):
        return _from_number(value)
    if getattr(value, "shape", None) == () and hasattr(value, "dtype"):  # a numpy number
        return _from_number(value)
    if isinstance(value, (bytes, bytearray)):
        return None, INVALID
    text = clean_text(value)
    if not text:
        return None, EMPTY
    if not NUMBER_PATTERN.fullmatch(text):
        return None, INVALID
    return _from_number(text.replace(",", "."))


def number_or_none(value) -> Optional[float]:
    """The finite number of ``value``, else None (blank or invalid)."""
    return parse_number(value)[0]


def is_blank(value) -> bool:
    """``value`` is None or blank text (status ``"empty"``)."""
    return parse_number(value)[1] == EMPTY


__all__ = [
    "EMPTY",
    "INVALID",
    "JS_NUMBER_REGEX",
    "NUMBER_PATTERN",
    "OK",
    "clean_text",
    "is_blank",
    "number_or_none",
    "parse_number",
]
