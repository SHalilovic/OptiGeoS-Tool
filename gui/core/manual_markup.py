# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Markdown of the user manual as HTML, for the PDF and for the in-app manual.

One text per language, ``docs/manual/pdf/user_manual_en.md`` and ``handbuch_de.md``
(:func:`gui.core.paths.manual_path`), with its pictures in ``docs/manual/pdf/img/``.
``scripts/manual/build_pdf.py`` turns it into the PDF manual (``Converter(..., target="pdf")``:
HTML for Qt WebEngine, the pictures embedded), the manual window
(:mod:`gui.dialogs.manual_dialog`) shows it in a ``QTextBrowser`` (``target="app"``: the
subset of HTML Qt's rich text knows, the pictures as file URLs).  A small converter for the
subset below, no new dependency, no Qt import.

**The Markdown subset** (picture paths relative to the Markdown file; the same text is
the in-app manual):

- Front matter (optional, the first lines)::

      ---
      title: OptiGeoS – Benutzerhandbuch
      subtitle: Planung von Erdwärmesondenfeldern
      version: Version 1.0 · Dezember 2026
      ---

  Without it the first ``#`` heading is the title.
- ``# Chapter`` (a new page, numbered 1, 2, …), ``## Section`` (numbered 1.1, …),
  ``### Subsection`` (not numbered); ``{-}`` at the end of a heading: not numbered (e.g.
  ``# Anhang: Begriffe {-}``).  Chapters and sections are listed in the contents.
- Paragraphs (lines joined), ``**bold**``, ``*italic*``, ```code```, ``[text](https://…)``,
  a line ending in two spaces or a backslash breaks the line.
- Lists: ``- item`` / ``* item`` and ``1. item``; an item indented by two or more spaces
  under another is nested; an indented line continues the item.
- Pictures: a line ``![Caption](img/de/03_project_overview.png)`` is a figure "Abbildung n:
  Caption" ("Figure n: …"), at its natural size (1 px = 1/96 in) and at most the text
  width, never split from its caption; ``{width=60%}`` after it sets the width,
  ``{#fig-overview}`` gives it a name: ``@fig-overview`` in the text becomes "Abbildung n".
- Boxes: a block quote whose first word is ``Tipp:`` / ``Tip:`` (green), ``Hinweis:`` /
  ``Note:`` (blue) or ``Achtung:`` / ``Warning:`` (amber), also in bold.  Other block quotes
  are indented text.
- Tables: pipe tables (``| a | b |`` with a ``|---|---|`` line under the header).
- ``<!-- pagebreak -->`` starts a new page; other HTML comments are left out.
- Fenced code blocks (````` `` ``` `` `````).
"""

from __future__ import annotations

import base64
import html
import os
import pathlib
import re


TEXTS = {
    "de": {"figure": "Abbildung", "contents": "Inhalt", "page": "Seite %1 von %2",
           "footer": "OptiGeoS – Benutzerhandbuch", "title": "OptiGeoS – Benutzerhandbuch"},
    "en": {"figure": "Figure", "contents": "Contents", "page": "Page %1 of %2",
           "footer": "OptiGeoS – User manual", "title": "OptiGeoS – User manual"},
}
BOXES = {
    "tip": ("tipp", "tip"),
    "note": ("hinweis", "note"),
    "warn": ("achtung", "warnung", "warning", "wichtig", "important"),
}


# ---------------------------------------------------------------------------------------
# Markdown -> HTML
# ---------------------------------------------------------------------------------------
_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*", re.S)  # bold may span the lines of a paragraph
_ITALIC = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_FIGREF = re.compile(r"@(fig-[A-Za-z0-9_-]+)")
_IMAGE_LINE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\)(?P<attrs>(\{[^}]*\})*)\s*$")
_HEADING = re.compile(r"^(#{1,4})\s+(.*?)\s*(\{-\})?\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_NUMBER = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


#: the boxes in the app: a one-cell table in the PDF's colours (Qt's rich text has no
#: rounded or left-bordered blocks)
APP_BOX_COLORS = {"tip": "#EEF6E8", "note": "#EAF2FB", "warn": "#FFF7E0"}
#: the style sheet of the in-app manual (``QTextDocument.setDefaultStyleSheet``)
APP_CSS = """
.boxlabel { font-weight: bold; }
.fignum { font-weight: bold; }
.caption { color: #475569; }
th { background-color: #EEF2E6; }
code { font-family: Consolas, "Courier New", monospace; }
pre { font-family: Consolas, "Courier New", monospace; }
.missing { color: #B91C1C; }
"""


class Converter:
    """One Markdown document to HTML: headings (numbered, with ids), figures (numbered),
    the contents entries and the pictures it uses.

    ``target="pdf"``: the HTML of the PDF (Qt WebEngine, the pictures embedded as data
    URIs).  ``target="app"``: the subset Qt's rich text shows (``QTextBrowser.setHtml``):
    headings ``<h2>`` (chapter) to ``<h5>`` without ids (the window finds the target ``hN``
    of a contents link as the N-th heading, a figure ``fig-x`` by its caption), the pictures
    as file URLs (:attr:`figure_files`: URL -> (path, width in % of the text width)), boxes
    and tables as HTML tables, no page breaks."""

    def __init__(self, text, base_dir, lang, target="pdf"):
        self.base_dir = base_dir
        self.lang = lang
        self.target = target
        self.meta = {}
        self.headings = []  # (level, number, text, id)
        self.figures = {}  # name -> number
        self.pictures = []  # absolute paths
        self.figure_files = {}  # app: file URL -> (path, width in % of the text width)
        self.missing = []
        self._counters = [0, 0]
        self._figure = 0
        self._heading_id = 0
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = self._front_matter(text)
        self._lines = text.split("\n")
        self._figure_names()

    # -- front matter and figure names ---------------------------------------------------
    def _front_matter(self, text):
        match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not match:
            return text
        for line in match.group(1).split("\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                self.meta[key.strip().lower()] = value.strip()
        return text[match.end():]

    def _figure_names(self):
        """The numbers of the named figures (a reference may come before its figure)."""
        number = 0
        for line in self._lines:
            match = _IMAGE_LINE.match(line.strip())
            if match:
                number += 1
                name = re.search(r"\{#(fig-[A-Za-z0-9_-]+)\}", match.group("attrs") or "")
                if name:
                    self.figures[name.group(1)] = number

    # -- inline ---------------------------------------------------------------------------
    def inline(self, text):
        """Inline Markdown of one paragraph's text (HTML escaped)."""
        codes = []

        def keep_code(match):
            codes.append(f"<code>{html.escape(match.group(1))}</code>")
            return f"\x00{len(codes) - 1}\x00"

        text = _CODE.sub(keep_code, text)
        text = html.escape(text, quote=False)
        text = _LINK.sub(lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>', text)
        text = _BOLD.sub(r"<strong>\1</strong>", text)
        text = _ITALIC.sub(r"<em>\1</em>", text)
        figure_word = TEXTS[self.lang]["figure"]

        def figref(match):
            number = self.figures.get(match.group(1))
            if number is None:
                self.missing.append(f"figure reference @{match.group(1)}")
                return match.group(0)
            return f'<a href="#{match.group(1)}">{figure_word}&nbsp;{number}</a>'

        text = _FIGREF.sub(figref, text)
        text = re.sub(r"(  |\\)\n", "<br/>", text)
        return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)

    # -- blocks ---------------------------------------------------------------------------
    def convert(self):
        """The HTML of the whole document (block by block)."""
        out = []
        lines = self._lines
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue
            if stripped.startswith("<!--"):
                end = i
                while end < len(lines) and "-->" not in lines[end]:
                    end += 1
                if "pagebreak" in stripped.lower() and self.target == "pdf":
                    out.append('<div class="pagebreak"></div>')
                i = end + 1
                continue
            if stripped.startswith("```"):
                end = i + 1
                while end < len(lines) and not lines[end].strip().startswith("```"):
                    end += 1
                code = "\n".join(lines[i + 1:end])
                out.append(f"<pre>{html.escape(code)}</pre>")
                i = end + 1
                continue
            heading = _HEADING.match(line)
            if heading:
                out.append(self._heading(len(heading.group(1)), heading.group(2),
                                         bool(heading.group(3))))
                i += 1
                continue
            image = _IMAGE_LINE.match(stripped)
            if image:
                out.append(self._figure_html(image))
                i += 1
                continue
            if stripped.startswith(">"):
                block = []
                while i < len(lines) and lines[i].strip().startswith(">"):
                    block.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                out.append(self._quote(block))
                continue
            if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
                block = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    block.append(lines[i])
                    i += 1
                out.append(self._table(block))
                continue
            if _BULLET.match(line) or _NUMBER.match(line):
                block = []
                while i < len(lines):
                    current = lines[i]
                    if not current.strip():
                        # a blank line ends the list unless an item or an indented line follows
                        nxt = lines[i + 1] if i + 1 < len(lines) else ""
                        if nxt.strip() and (_BULLET.match(nxt) or _NUMBER.match(nxt)
                                            or nxt.startswith("  ")):
                            i += 1
                            continue
                        break
                    item = _BULLET.match(current) or _NUMBER.match(current)
                    other_block = _HEADING.match(current) or current.strip().startswith(
                        ("!", ">", "|"))
                    if block and not item and not current.startswith(" ") and other_block:
                        break
                    block.append(current)
                    i += 1
                out.append(self._list(block))
                continue
            # a paragraph: until a blank line or another block
            block = [line]
            i += 1
            while i < len(lines):
                nxt = lines[i]
                s = nxt.strip()
                table = (s.startswith("|") and i + 1 < len(lines)
                         and _TABLE_SEP.match(lines[i + 1]))
                if (not s or _HEADING.match(nxt) or _IMAGE_LINE.match(s)
                        or s.startswith((">", "```", "<!--"))
                        or _BULLET.match(nxt) or _NUMBER.match(nxt) or table):
                    break
                block.append(nxt)
                i += 1
            # a line ending in two spaces keeps them (a line break, see inline())
            joined = "\n".join(b.lstrip() if b.endswith("  ") else b.strip() for b in block)
            out.append(f"<p>{self.inline(joined)}</p>")
        return "\n".join(out)

    def _heading(self, level, text, unnumbered):
        self._heading_id += 1
        anchor = f"h{self._heading_id}"
        number = ""
        if level <= 2 and not unnumbered:
            if level == 1:
                self._counters = [self._counters[0] + 1, 0]
                number = f"{self._counters[0]}"
            else:
                self._counters[1] += 1
                number = f"{self._counters[0]}.{self._counters[1]}"
        if level <= 2:
            self.headings.append((level, number, text, anchor))
        if self.target == "app":
            # h1 is the manual's title.  No <a name>: Qt makes the heading's text an anchor
            # fragment then (coloured like a link); the window finds heading N by its order
            shown = (f"{number}&nbsp;&nbsp;" if number else "") + self.inline(text)
            return f"<h{level + 1}>{shown}</h{level + 1}>"
        tag = f"h{min(level, 4)}"
        shown = (f'<span class="num">{number}</span>' if number else "") + self.inline(text)
        cls = ' class="chapter"' if level == 1 else ""
        return (f'<{tag} id="{anchor}"{cls}><span class="mark" data-mark="{anchor}"></span>'
                f"{shown}</{tag}>")

    def _picture_uri(self, src):
        path = src if os.path.isabs(src) else os.path.normpath(os.path.join(self.base_dir, src))
        if not os.path.isfile(path):
            self.missing.append(src)
            return None, path
        self.pictures.append(path)
        if self.target == "app":
            return pathlib.Path(path).as_uri(), path
        ext = os.path.splitext(path)[1].lower()
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".svg": "image/svg+xml"}.get(ext, "application/octet-stream")
        with open(path, "rb") as handle:
            data = base64.b64encode(handle.read()).decode("ascii")
        return f"data:{mime};base64,{data}", path

    def _figure_html(self, match):
        self._figure += 1
        number = self._figure
        attrs = match.group("attrs") or ""
        name = re.search(r"\{#(fig-[A-Za-z0-9_-]+)\}", attrs)
        width = re.search(r"\{width=(\d+(?:\.\d+)?)(%|mm)\}", attrs)
        uri, path = self._picture_uri(match.group("src"))
        caption = self.inline(match.group("alt"))
        word = TEXTS[self.lang]["figure"]
        if self.target == "app":
            # the window sets the width in pixels (manual_dialog.fit_figures)
            pct = float(width.group(1)) if width and width.group(2) == "%" else 100.0
            if uri:
                self.figure_files[uri] = (path, pct)
            img = (f'<img src="{html.escape(uri)}"/>' if uri
                   else f'<span class="missing">{html.escape(os.path.basename(path))}</span>')
            return (f'<p align="center">{img}</p>\n<p align="center" class="caption">'
                    f'<span class="fignum">{word}&nbsp;{number}:</span> {caption}</p>')
        style = f' style="width:{width.group(1)}{width.group(2)}"' if width else ""
        anchor = f' id="{name.group(1)}"' if name else ""
        img = (f'<img src="{uri}"{style} alt=""/>' if uri
               else f'<div class="missing">{html.escape(os.path.basename(path))}</div>')
        return (f'<figure{anchor}>{img}<figcaption><span class="fignum">{word}&nbsp;{number}:'
                f"</span> {caption}</figcaption></figure>")

    def _quote(self, block):
        text = "\n".join(block).strip()
        first = re.match(r"^(\*\*)?([A-Za-zÄÖÜäöü]+):(\*\*)?\s*", text)
        kind = None
        if first:
            word = first.group(2).lower()
            kind = next((k for k, words in BOXES.items() if word in words), None)
        paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
        if kind is None:
            body = "".join(f"<p>{self.inline(p)}</p>" for p in paragraphs)
            return f"<blockquote>{body}</blockquote>"
        label = first.group(2)
        rest = text[first.end():]
        paragraphs = [p for p in re.split(r"\n\s*\n", rest) if p.strip()] or [""]
        body = (f'<p><span class="boxlabel">{html.escape(label)}:</span> '
                f"{self.inline(paragraphs[0])}</p>")
        body += "".join(f"<p>{self.inline(p)}</p>" for p in paragraphs[1:])
        if self.target == "app":
            return (f'<table width="100%" cellspacing="0" cellpadding="8" '
                    f'bgcolor="{APP_BOX_COLORS[kind]}"><tr><td>{body}</td></tr></table>')
        return f'<div class="box {kind}">{body}</div>'

    def _table(self, block):
        def cells(line):
            line = line.strip()
            if line.startswith("|"):
                line = line[1:]
            if line.endswith("|"):
                line = line[:-1]
            return [c.strip() for c in re.split(r"(?<!\\)\|", line)]

        head = cells(block[0])
        aligns = []
        for spec in cells(block[1]):
            if spec.startswith(":") and spec.endswith(":"):
                aligns.append("center")
            elif spec.endswith(":"):
                aligns.append("right")
            else:
                aligns.append("")
        rows = [cells(line) for line in block[2:]]

        def td(tag, text, index):
            align = aligns[index] if index < len(aligns) else ""
            style = f' style="text-align:{align}"' if align else ""
            return f"<{tag}{style}>{self.inline(text.replace(chr(92) + '|', '|'))}</{tag}>"

        top = "".join(td("th", c, n) for n, c in enumerate(head))
        body = "".join(
            "<tr>" + "".join(td("td", c, n) for n, c in enumerate(r)) + "</tr>" for r in rows
        )
        if self.target == "app":
            return ('<table border="1" cellspacing="0" cellpadding="4" width="100%" '
                    'style="border-collapse: collapse; border-color: #CBD5E1;">'
                    f"<thead><tr>{top}</tr></thead><tbody>{body}</tbody></table>")
        return f"<table><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table>"

    def _list(self, block):
        """Nested lists from the lines of a list block (indentation = nesting)."""
        items = []  # (indent, ordered, text lines)
        for line in block:
            bullet = _BULLET.match(line)
            number = _NUMBER.match(line)
            match = bullet or number
            if match:
                indent = len(match.group(1).expandtabs(4))
                items.append([indent, number is not None, [match.group(3)]])
            elif items:
                items[-1][2].append(line.strip())
        html_out = []
        stack = []  # (indent, tag)
        for indent, ordered, text in items:
            tag = "ol" if ordered else "ul"
            while stack and indent < stack[-1][0]:
                html_out.append(f"</li></{stack.pop()[1]}>")
            if not stack or indent > stack[-1][0]:
                html_out.append(f"<{tag}>")
                stack.append((indent, tag))
            else:
                html_out.append("</li>")
            html_out.append(f"<li>{self.inline(chr(10).join(text))}")
        while stack:
            html_out.append(f"</li></{stack.pop()[1]}>")
        return "".join(html_out)
