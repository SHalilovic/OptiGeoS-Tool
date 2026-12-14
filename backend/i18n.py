# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts the backend shows to the user (notes, run messages, set-up errors).

The backend has no Qt.  The app sets a translate hook at start-up
(``QCoreApplication.translate``, see ``gui.core.i18n.apply_language``), so the
texts follow the app language; without a hook (scripts, stage checks) the
English source text is returned.  Every backend text has the one context
:data:`CONTEXT`.

A text with values is a template: translate it, then fill it in, e.g.
``ui_text("Time step {h:g} h is not possible").format(h=1.5)``.  The template must
be a string literal in the ``ui_text(...)`` call (``scripts/translations.py``
reads it from there), never an f-string.

Language-neutral notes (batch T3).  :func:`ui_text` returns a :class:`UiText`: the
very string it returned before (so every display, comparison, hash and run key is
unchanged) that also remembers how it was made, its ``node`` (JSON data: the
English source, the context and the values).  ``format``, ``replace`` (Qt's
``%1``), ``+`` and ``strip`` / ``lstrip`` / ``rstrip`` keep the node, so a stored
note can be shown again in another language (:func:`render`, :func:`decode_note`);
run folders and run logs keep English (:func:`in_english`).  Every other string
operation (``str.join``, ``%``, an f-string with more text, ``lower``, slicing)
gives a plain ``str``: the text stays right in the language it was made in, only
its structure is lost.  So a note is made with :func:`ui_text` (or
:func:`as_ui_text` for a text Qt translated), a name is put in front with
``f"{name}: " + note`` and notes are joined with :func:`ui_join`.

Node format (frozen; JSON):

* template ``{"t": source, "c": context}``, plus ``"p": [value, ...]`` and / or
  ``"a": {name: value}`` once ``format`` filled it in (``"p": []`` for a
  ``format()`` without values);
* replace ``{"t": source, "c": context, "r": [[old, value], ...]}``;
* join ``{"j": [value, ...]}``;
* strip ``{"s": "strip" | "lstrip" | "rstrip", "k": chars or null, "x": value}``.

A value is a str, int, float, bool, null or a node (numpy numbers become int /
float, anything else its text).  Rendering translates each template
(``translate(context, source)``, the source when there is no translation), renders
nested nodes first and passes numbers raw, so ``{h:g}`` formats as before; a
translation that does not fit its values falls back to the English template.
"""
from __future__ import annotations

import numbers
from typing import Callable, Iterable, Optional

#: translation context of every backend text
CONTEXT = "Backend"

_translate: Optional[Callable[[str, str], str]] = None

_STRIPS = ("strip", "lstrip", "rstrip")
# errors of a translated template that does not fit its values (a wrong placeholder)
_FILL_ERRORS = (KeyError, IndexError, ValueError, TypeError, AttributeError)


def _english(_context: str, text: str) -> str:
    return text


#: the translate function of the source language: ``render(note, ENGLISH)`` is English
ENGLISH: Callable[[str, str], str] = _english


def set_translator(translate: Optional[Callable[[str, str], str]]) -> None:
    """Use ``translate(context, text)`` for every backend text (None: English)."""
    global _translate  # pylint: disable=global-statement  # the app's one hook
    _translate = translate


def _hook() -> Callable[[str, str], str]:
    """The app's translate function (English without a hook)."""
    return _translate if _translate is not None else ENGLISH


class UiText(str):
    """A text in the app language that remembers how it was made (``node``, JSON data).

    It is the same string as a plain ``str`` of its text (equal, same hash); ``node``
    None makes it behave like a plain ``str``.  Never changed in place, so a copy is
    the object itself.
    """

    __slots__ = ("node",)

    def __new__(cls, text: str = "", node=None):
        obj = super().__new__(cls, text)
        obj.node = node
        return obj

    def __str__(self):
        # str(note) keeps the message (a plain str would drop it)
        return self

    def __getnewargs__(self):
        return (str.__str__(self), self.node)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def format(self, *args, **kwargs):
        """``str.format``; the result keeps the values when this is a bare template.

        Formatting an already filled, joined or stripped text gives a plain ``str``
        (or, like ``str.format``, the note itself when it has nothing to fill in).
        So does a value whose text the node cannot keep exactly (an object other
        than a text or a number whose formatting differs once it is stored).
        """
        text = str.format(self, *args, **kwargs)
        node = self.node
        if not _is_bare(node):
            return text
        p = [_value(a) for a in args]
        a = {str(k): _value(v) for k, v in kwargs.items()}
        try:  # the stored values give the same text (numbers raw, texts as they are)
            same = str.format(
                self,
                *[x if isinstance(x, str) else v for x, v in zip(args, p)],
                **{k: (x if isinstance(x, str) else a[str(k)]) for k, x in kwargs.items()},
            ) == text
        except Exception:  # pylint: disable=broad-exception-caught  # any value error: no node
            same = False
        if not same:
            return text
        new = {"t": node["t"], "c": node["c"]}
        if args or not kwargs:
            new["p"] = p
        if kwargs:
            new["a"] = a
        return UiText(text, new)

    def replace(self, old, new, count=-1):
        """``str.replace`` (Qt's ``%1`` style); the result keeps the value when this is a
        template or an earlier replace and every occurrence is replaced."""
        text = str.replace(self, old, new, count)
        node = self.node
        if (count != -1 or not isinstance(node, dict) or "t" not in node or "p" in node
                or "a" in node or not isinstance(old, str) or not isinstance(new, str)):
            return text
        pairs = [list(pair) for pair in node.get("r") or []]
        pairs.append([str.__str__(old), _value(new)])
        return UiText(text, {"t": node["t"], "c": node["c"], "r": pairs})

    def __add__(self, other):
        if not isinstance(other, str):
            return NotImplemented
        return UiText(str.__add__(self, other), {"j": _parts(self) + _parts(other)})

    def __radd__(self, other):
        if not isinstance(other, str):
            return NotImplemented
        return UiText(str.__add__(other, self), {"j": _parts(other) + _parts(self)})

    def strip(self, chars=None):
        """``str.strip``; the result keeps the message."""
        return self._stripped("strip", chars)

    def lstrip(self, chars=None):
        """``str.lstrip``; the result keeps the message."""
        return self._stripped("lstrip", chars)

    def rstrip(self, chars=None):
        """``str.rstrip``; the result keeps the message."""
        return self._stripped("rstrip", chars)

    def _stripped(self, name: str, chars):
        text = getattr(str, name)(self, chars)
        if len(text) == len(self):
            return self
        if self.node is None or (chars is not None and not isinstance(chars, str)):
            return text
        keep = None if chars is None else str.__str__(chars)
        return UiText(text, {"s": name, "k": keep, "x": self.node})


def _is_bare(node) -> bool:
    """A template node nothing was filled into yet."""
    return isinstance(node, dict) and set(node) == {"t", "c"}


def _value(value):
    """``value`` as node data: the node of a UiText, a text, a plain number, bool or None;
    anything else its text."""
    if isinstance(value, UiText):
        return value.node if value.node is not None else str.__str__(value)
    if isinstance(value, str):
        return str.__str__(value)
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return float(value)
    if type(value).__name__ == "bool_":  # numpy's bool
        return bool(value)
    return str(value)


def _parts(value) -> list:
    """The parts ``value`` adds to a join node (a join's own parts; an empty text none)."""
    if isinstance(value, UiText) and isinstance(value.node, dict) and "j" in value.node:
        return list(value.node["j"])
    if isinstance(value, str) and not value:
        return []
    return [_value(value)]


def ui_text(text: str) -> UiText:
    """``text`` in the app language (the English source without a hook), as a
    :class:`UiText` that keeps the source (context :data:`CONTEXT`)."""
    shown = text
    if _translate is not None:
        try:
            shown = _translate(CONTEXT, text) or text
        except Exception:  # pylint: disable=broad-exception-caught  # a text must never break a run
            shown = text
    return UiText(shown, {"t": str.__str__(text), "c": CONTEXT})


def as_ui_text(text: str, source: str, context: str) -> UiText:
    """``text``, already translated from ``source`` in ``context`` (``self.tr`` /
    ``QCoreApplication.translate``), as a :class:`UiText`.  A rewording must change the
    translate call and ``source`` together."""
    return UiText(text, {"t": str.__str__(source), "c": str.__str__(context)})


def ui_join(sep: str, items: Iterable[str]) -> str:
    """``sep.join(items)``; a :class:`UiText` (join node) when ``sep`` or an item is one."""
    items = list(items)
    text = str.join(sep, items)
    if not any(isinstance(x, UiText) and x.node is not None for x in (sep, *items)):
        return text
    parts = []
    for index, item in enumerate(items):
        if index:
            parts.extend(_parts(sep))
        parts.extend(_parts(item))
    return UiText(text, {"j": parts})


def encode_note(note):
    """A note as it is stored: the node of a :class:`UiText` (a dict), else its text."""
    if isinstance(note, UiText) and isinstance(note.node, dict):
        return note.node
    if note is None:
        return ""
    return str.__str__(note) if isinstance(note, str) else str(note)


def decode_note(stored, text: Optional[str] = None) -> str:
    """A stored note (:func:`encode_note`) in the app language: a node gives a
    :class:`UiText` (so it is stored the same way again); a text stays as it is.
    ``text``: the text stored with it, used when the node cannot be rendered."""
    if isinstance(stored, dict):
        try:
            return UiText(_render(stored, _hook()), stored)
        except Exception:  # pylint: disable=broad-exception-caught  # a damaged node: its text
            if text is not None:
                return text
            return render(stored, ENGLISH)
    if isinstance(stored, str):
        return stored
    if text is not None:
        return text
    return "" if stored is None else str(stored)


def render(note, translate: Optional[Callable[[str, str], str]] = None) -> str:
    """``note`` (a :class:`UiText`, a node or a text) as a plain ``str`` in the language
    of ``translate(context, source)`` (None: the app's hook).  Never raises: a node that
    cannot be rendered gives the text it came with (or its English rendering, or "")."""
    translate = translate or _hook()
    if isinstance(note, UiText):
        node, fallback = note.node, str.__str__(note)
        if not isinstance(node, dict):
            return fallback
    elif isinstance(note, dict):
        node, fallback = note, None
    elif note is None:
        return ""
    else:
        return str.__str__(note) if isinstance(note, str) else str(note)
    try:
        return _render(node, translate)
    except Exception:  # pylint: disable=broad-exception-caught  # never break a display
        if fallback is not None:
            return fallback
        try:
            return _render(node, ENGLISH)
        except Exception:  # pylint: disable=broad-exception-caught  # a damaged node
            return ""


def in_english(note) -> str:
    """``note`` in English (run folders, run logs, ``joint_config.json``)."""
    return render(note, ENGLISH)


def _translated(translate, context: str, source: str) -> str:
    try:
        return translate(context, source) or source
    except Exception:  # pylint: disable=broad-exception-caught  # the source instead
        return source


def _render(node, translate) -> str:
    """The text of a node value (raises on a damaged node)."""
    if not isinstance(node, dict):
        if node is None:
            return ""
        return node if isinstance(node, str) else str(node)
    if "j" in node:
        return "".join(_render(part, translate) for part in node["j"])
    if "s" in node:
        name = node["s"]
        if name not in _STRIPS:
            raise ValueError(f"unknown strip {name!r}")
        return getattr(str, name)(_render(node["x"], translate), node.get("k"))
    source = node["t"]
    if not isinstance(source, str):
        raise ValueError("a template node without its source text")
    template = _translated(translate, node.get("c") or CONTEXT, source)
    try:
        return _fill(template, node, translate)
    except _FILL_ERRORS:
        if template == source:
            raise
        return _fill(source, node, translate)


def _fill(template: str, node: dict, translate) -> str:
    if "p" in node or "a" in node:
        args = [_arg(v, translate) for v in node.get("p") or []]
        kwargs = {str(k): _arg(v, translate) for k, v in (node.get("a") or {}).items()}
        template = template.format(*args, **kwargs)
    for old, new in node.get("r") or []:
        template = template.replace(old, _render(new, translate))
    return template


def _arg(value, translate):
    # a node is rendered; texts, numbers, bools and None are passed raw
    return _render(value, translate) if isinstance(value, dict) else value


__all__ = [
    "CONTEXT",
    "ENGLISH",
    "UiText",
    "as_ui_text",
    "decode_note",
    "encode_note",
    "in_english",
    "render",
    "set_translator",
    "ui_join",
    "ui_text",
]
