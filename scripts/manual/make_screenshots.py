# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pictures of the PDF user manual (``docs/manual/pdf/img/<lang>/<nn>_<name>.png``).

    python -B scripts/manual/make_screenshots.py de
    python -B scripts/manual/make_screenshots.py en --part start,overview
    python -B scripts/manual/make_screenshots.py de --list

The app runs offscreen (``QT_QPA_PLATFORM=offscreen`` with a 1920 × 1080 screen), with
temporary data, log and run folders, in the language given (set through the app's own
settings), text size 100 %, the app window 1440 × 900.  Every picture is ``widget.grab()``
of the app's own widgets (the app window, a page, a dialog, a menu), never of the screen;
the report pages (picture 31) are rendered from the PDF the app writes.

The project shown is a copy of ``test/Beispielprojekt.optigeos`` in a temporary folder,
named ``Beispielprojekt.optigeos``; in the copy every BHE system's limits apply to the BHE
inlet (the default of new projects).  Every path the pictures show reads
:data:`SHOWN_PATH` (the project page's ``project_path`` and the recent-projects list are
patched; the file is never saved).

Parts (each a process of its own when the script runs all of them; each < 5 min):

- ``start``: start page, New project, Project location, Settings, Library.
- ``overview``: project overview, system menu, Rename question, "Not saved", Help menu,
  Project details.
- ``config``: System configuration (map, layout editor, table, templates, max. in area).
- ``subsurface``: Subsurface page, layer table pop-up, profile menu, ground temperature,
  groundwater block.
- ``forms``: BHE page (marked field, empty fields), demand window, template window,
  conversion card, simulation parameters, optimization settings.
- ``checks``: Summary with a blocking problem, blocked start, BHE distance question, an
  error message with "Show details".
- ``sim``: a simulation of system 1 (about 10 s): Simulation results, ground temperature
  map, last-year chart, permit test, "Results and borehole layout", report window and the
  report's first pages.
- ``opt``: a length optimization of system 1 (about 20 s): "Optimization in progress",
  Optimization results with "Adopt into the project", the Adopt question.

``docs/manual/pdf/img/manifest.json`` lists every picture (:data:`PICTURES`): its chapter,
titles, what it shows and its numbered callouts (red circles painted onto the picture at
the widgets they point to, from the widgets' geometry).  Web maps wait until their tiles
are loaded (at most :data:`TILE_WAIT_S`); without a network the maps show their grid
background and the script says so.
"""

from __future__ import annotations

import functools
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
IMG_DIR = os.path.join(ROOT, "docs", "manual", "pdf", "img")
MANIFEST = os.path.join(IMG_DIR, "manifest.json")
#: the path every picture shows for the example project
SHOWN_PATH = r"C:\Projekte\Beispielprojekt.optigeos"
SHOWN_NAME = "Beispielprojekt.optigeos"
#: the app window [px] and the offscreen screen [px]
WINDOW = (1440, 900)
SCREEN = (1920, 1080)
#: the widest picture [px] (wider grabs are scaled down) and the largest file [bytes]
MAX_WIDTH = 1600
MAX_BYTES = 400 * 1024
#: the longest wait for the tiles of a web map [s]
TILE_WAIT_S = 25
#: the parts, in order
PARTS = ("start", "overview", "config", "subsurface", "forms", "checks", "sim", "opt")
#: callout colour
CALLOUT_RED = "#D32F2F"


# ---------------------------------------------------------------------------------------
# the picture list (the manifest): no, name, chapter, titles, what it shows, callouts
# ---------------------------------------------------------------------------------------
def _pic(no, name, chapter, title_en, title_de, shows, callouts=()):
    return {
        "no": no,
        "name": name,
        "chapter": chapter,
        "title_en": title_en,
        "title_de": title_de,
        "shows": shows,
        "callouts": [{"n": n, "label_en": en, "label_de": de} for n, en, de in callouts],
    }


PICTURES = []  # filled at the end of the module (_PICTURE_TABLE)


# ---------------------------------------------------------------------------------------
# environment (before Qt is imported)
# ---------------------------------------------------------------------------------------
def _setup_environment(tmp):
    """Offscreen Qt with a 1920 × 1080 screen, temporary data / log / numba folders."""
    cfg = os.path.join(tmp, "offscreen.json")
    with open(cfg, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "synchronousWindowSystemEvents": False,
                "windowFrameMargins": False,
                "screens": [
                    {
                        "name": "Screen1",
                        "x": 0,
                        "y": 0,
                        "width": SCREEN[0],
                        "height": SCREEN[1],
                        "logicalDpi": 96,
                        "logicalBaseDpi": 96,
                        "dpr": 1,
                    }
                ],
            },
            handle,
        )
    # the platform options are separated by ":", so the path goes without its drive letter
    # (the temporary folder is on the drive of the working folder; else 800 × 800)
    drive, rest = os.path.splitdrive(cfg)
    same_drive = os.path.splitdrive(os.getcwd())[0].lower() == drive.lower()
    os.environ["QT_QPA_PLATFORM"] = (
        "offscreen:configfile=" + rest.replace("\\", "/") if same_drive else "offscreen"
    )
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --disable-gpu-compositing"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    sys.dont_write_bytecode = True
    for key, sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
        os.environ[key] = os.path.join(tmp, sub)
        os.makedirs(os.environ[key], exist_ok=True)
    if not os.environ.get("NUMBA_CACHE_DIR"):
        os.environ["NUMBA_CACHE_DIR"] = os.path.join(tmp, "numba")
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)


# ---------------------------------------------------------------------------------------
# the run's state
# ---------------------------------------------------------------------------------------
class Run:
    """The state of one process: language, folders, app, notes, pictures made."""

    lang = "en"
    tmp = None
    out_dir = None
    app = None
    shell = None
    notes = []
    made = {}
    failed = []
    only = None  # picture numbers to make (None: all of the part)


def note(text):
    """Print and keep a note (shown again at the end of the part)."""
    print("note  " + text, flush=True)
    Run.notes.append(text)


def tr_text(de, en):
    """``de`` in German, ``en`` in English (texts the script itself types)."""
    return de if Run.lang == "de" else en


def settle(seconds=0.0, rounds=4):
    """Process events for at least ``seconds``."""
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance()
    end = time.perf_counter() + seconds
    while True:
        for _ in range(rounds):
            try:
                app.processEvents()
            except Exception:  # pylint: disable=broad-exception-caught  # a slot's error
                traceback.print_exc()
        if time.perf_counter() >= end:
            return
        time.sleep(0.02)


def wait_until(predicate, timeout, step=0.05):
    """Process events until ``predicate()`` or ``timeout`` seconds; the result."""
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        try:
            if predicate():
                return True
        except Exception:  # pylint: disable=broad-exception-caught
            pass
        settle(step)
    try:
        return bool(predicate())
    except Exception:  # pylint: disable=broad-exception-caught
        return False


# ---------------------------------------------------------------------------------------
# web maps
# ---------------------------------------------------------------------------------------
_TILE_JS = (
    "(function(){var a=document.querySelectorAll('img.leaflet-tile');"
    "var b=document.querySelectorAll('img.leaflet-tile.leaflet-tile-loaded');"
    "var m=document.querySelectorAll('.leaflet-container');"
    "return JSON.stringify({n:a.length,l:b.length,maps:m.length,"
    "ready:document.readyState});})()"
)


def web_views(root):
    """The visible QWebEngineViews below ``root``."""
    from PySide6.QtWebEngineWidgets import QWebEngineView  # pylint: disable=import-outside-toplevel

    views = [root] if isinstance(root, QWebEngineView) else []
    views += [v for v in root.findChildren(QWebEngineView) if v.isVisible() and v.width() > 20]
    return views


def _tile_state(view):
    out = {}

    def done(text):
        try:
            out.update(json.loads(text) if isinstance(text, str) and text else {})
        except ValueError:
            pass
        out["done"] = True

    try:
        view.page().runJavaScript(_TILE_JS, 0, done)
    except RuntimeError:
        return {}
    wait_until(lambda: out.get("done"), 3.0, 0.03)
    return out


def wait_for_maps(root, label, timeout=TILE_WAIT_S):
    """Wait until every visible web map below ``root`` has loaded its tiles (all of them,
    at least one), at most ``timeout`` s; a note when tiles are missing.  True when all
    maps have their tiles."""
    views = web_views(root)
    if not views:
        return True
    end = time.perf_counter() + timeout
    states = []
    while True:
        settle(0.25)
        states = [_tile_state(v) for v in views]
        complete = all(s.get("maps", 0) == 0 or (s.get("n", 0) > 0 and s.get("l") == s.get("n"))
                       for s in states)
        if complete and all(s.get("ready") == "complete" for s in states):
            settle(0.8)  # the fade-in of the last tiles
            return True
        if time.perf_counter() > end:
            break
    note(f"{label}: map tiles missing ({states}); the map shows its grid background "
         "(no network or a slow tile server)")
    return False


# ---------------------------------------------------------------------------------------
# grabbing and saving
# ---------------------------------------------------------------------------------------
def grab_image(widget, rect=None):
    """``widget.grab()`` as a QImage (``rect`` in the widget's coordinates)."""
    from PySide6.QtCore import QRect  # pylint: disable=import-outside-toplevel

    pixmap = widget.grab(rect) if rect is not None else widget.grab()
    image = pixmap.toImage()
    if rect is None and image.isNull():
        image = widget.grab(QRect(0, 0, widget.width(), widget.height())).toImage()
    return image


def rect_in(widget, root, margin=0):
    """The rectangle of ``widget`` in the coordinates of ``root`` (grown by ``margin``)."""
    from PySide6.QtCore import QPoint, QRect  # pylint: disable=import-outside-toplevel

    top_left = widget.mapTo(root, QPoint(0, 0))
    rect = QRect(top_left, widget.size())
    return rect.adjusted(-margin, -margin, margin, margin)


def hint_rect(widget, root):
    """The rectangle of ``widget``'s size hint at its place (a tick box or label without
    the empty room it stretches into)."""
    from PySide6.QtCore import QPoint, QRect  # pylint: disable=import-outside-toplevel

    hint = widget.sizeHint()
    return QRect(widget.mapTo(root, QPoint(0, 0)),
                 hint.boundedTo(widget.size()).expandedTo(hint.boundedTo(widget.size())))


def union_rect(widgets, root, margin=0):
    """The rectangle around ``widgets`` in ``root``'s coordinates (grown by ``margin``,
    inside ``root``)."""
    from PySide6.QtCore import QRect  # pylint: disable=import-outside-toplevel

    out = QRect()
    for widget in widgets:
        out = out.united(rect_in(widget, root))
    return out.adjusted(-margin, -margin, margin, margin).intersected(root.rect())


class Callout:
    """A numbered red circle at a widget (``where``: left, right, top, bottom, centre,
    topleft, topright) and, with ``box``, a red frame around it."""

    def __init__(self, n, widget, where="left", box=False, dx=0, dy=0, rect=None):
        self.n, self.widget, self.where, self.box = n, widget, where, box
        self.dx, self.dy, self.rect = dx, dy, rect


def paint_callouts(image, root, callouts, offset=None):
    """Paint ``callouts`` onto ``image`` (a grab of ``root``; ``offset`` the grab's
    top-left corner in ``root``)."""
    from PySide6.QtCore import QPoint, QRect, QRectF, Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QColor, QFont, QPainter, QPen  # pylint: disable=import-outside-toplevel

    if not callouts:
        return image
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    red = QColor(CALLOUT_RED)
    radius = 13
    font = QFont("Segoe UI")
    font.setPixelSize(16)
    font.setBold(True)
    painter.setFont(font)
    shift = offset if offset is not None else QPoint(0, 0)
    for c in callouts:
        rect = c.rect if c.rect is not None else rect_in(c.widget, root)
        rect = QRect(rect.topLeft() - shift, rect.size())
        if c.box:
            painter.setPen(QPen(red, 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(rect.adjusted(-3, -3, 3, 3)), 5, 5)
        gap = radius + (6 if c.box else 3)
        points = {
            "left": QPoint(rect.left() - gap, rect.center().y()),
            "right": QPoint(rect.right() + gap, rect.center().y()),
            "top": QPoint(rect.center().x(), rect.top() - gap),
            "bottom": QPoint(rect.center().x(), rect.bottom() + gap),
            "centre": rect.center(),
            "topleft": QPoint(rect.left() - gap + radius, rect.top() - gap + radius),
            "topright": QPoint(rect.right() + gap - radius, rect.top() - gap + radius),
            "inleft": QPoint(rect.left() + radius + 4, rect.center().y()),
            "inright": QPoint(rect.right() - radius - 4, rect.center().y()),
        }
        centre = points.get(c.where, points["left"]) + QPoint(c.dx, c.dy)
        # keep the circle inside the picture
        x = min(max(centre.x(), radius + 2), image.width() - radius - 3)
        y = min(max(centre.y(), radius + 2), image.height() - radius - 3)
        circle = QRectF(x - radius, y - radius, 2 * radius, 2 * radius)
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.setBrush(red)
        painter.drawEllipse(circle)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(c.n))
    painter.end()
    return image


def _png_bytes(pil_image, **kwargs):
    buffer = io.BytesIO()
    pil_image.save(buffer, format="PNG", optimize=True, **kwargs)
    return buffer.getvalue()


def save_picture(no, image, *, callouts=None, root=None, offset=None):
    """Save picture ``no`` (a QImage): callouts painted, at most :data:`MAX_WIDTH` px wide,
    an optimized PNG under :data:`MAX_BYTES` (256 colours when the full-colour file is
    larger)."""
    from PIL import Image  # pylint: disable=import-outside-toplevel  # comes with matplotlib
    from PySide6.QtCore import QBuffer, QIODevice  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QImage  # pylint: disable=import-outside-toplevel

    pic = picture(no)
    if image is None or image.isNull() or image.width() < 10 or image.height() < 10:
        Run.failed.append(f"{no:02d} {pic['name']}: empty grab")
        print(f"FAIL  {no:02d}_{pic['name']}: empty grab", flush=True)
        return None
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    if callouts:
        paint_callouts(image, root, callouts, offset)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    pil = Image.open(io.BytesIO(bytes(buffer.data())))
    if pil.mode in ("RGBA", "LA", "P"):
        # a window's transparent margin (the shadow of a card dialog) on white paper
        pil = pil.convert("RGBA")
        paper = Image.new("RGB", pil.size, (255, 255, 255))
        paper.paste(pil, mask=pil.split()[3])
        pil = paper
    else:
        pil = pil.convert("RGB")
    if pil.width > MAX_WIDTH:
        pil = pil.resize((MAX_WIDTH, round(pil.height * MAX_WIDTH / pil.width)), Image.LANCZOS)
    data = _png_bytes(pil)
    if len(data) > 250 * 1024:
        quantized = pil.quantize(colors=256, method=Image.Quantize.MEDIANCUT,
                                 dither=Image.Dither.NONE)
        small = _png_bytes(quantized)
        if len(small) < len(data):
            data = small
    while len(data) > MAX_BYTES and pil.width > 600:
        pil = pil.resize((round(pil.width * 0.9), round(pil.height * 0.9)), Image.LANCZOS)
        data = _png_bytes(pil.quantize(colors=256, method=Image.Quantize.MEDIANCUT,
                                       dither=Image.Dither.NONE))
    path = os.path.join(Run.out_dir, f"{no:02d}_{pic['name']}.png")
    with open(path, "wb") as handle:
        handle.write(data)
    Run.made[no] = (pil.width, pil.height, len(data))
    print(f"ok    {no:02d}_{pic['name']}.png  {pil.width} x {pil.height}  "
          f"{len(data) / 1024:.0f} kB", flush=True)
    return path


def wanted(no):
    """Picture ``no`` is to be made (``--only`` not given, or it names ``no``)."""
    return Run.only is None or no in Run.only


def picture(no):
    """The entry of picture ``no`` in :data:`PICTURES`."""
    return next(p for p in PICTURES if p["no"] == no)


# ---------------------------------------------------------------------------------------
# questions and message boxes
# ---------------------------------------------------------------------------------------
class BoxGrab:
    """While active, ``QMessageBox.exec`` (called from Python) shows the box, saves it as
    picture ``no`` (once; ``None``: not saved) and clicks the button whose text is
    ``button`` (None: the escape button)."""

    def __init__(self, no=None, button=None, callouts=None):
        self.no, self.button, self.callouts = no, button, callouts
        self.boxes = []
        self._saved = None

    def __enter__(self):
        from PySide6.QtWidgets import QMessageBox  # pylint: disable=import-outside-toplevel

        self._cls = QMessageBox
        self._saved = QMessageBox.exec
        grabber = self

        def fake(box):
            box.show()
            settle(0.4)
            box.adjustSize()
            settle(0.2)
            grabber.boxes.append({"title": box.windowTitle(), "text": box.text(),
                                  "buttons": [b.text() for b in box.buttons()]})
            if grabber.no is not None and wanted(grabber.no):
                save_picture(grabber.no, grab_image(box),
                             callouts=grabber.callouts(box) if callable(grabber.callouts) else None,
                             root=box)
                grabber.no = None
            target = None
            for b in box.buttons():
                if grabber.button is not None and b.text() == grabber.button:
                    target = b
            if target is None:
                target = box.escapeButton() or (box.buttons()[-1] if box.buttons() else None)
            if target is not None:
                target.click()
            box.hide()
            return 0

        QMessageBox.exec = fake
        return self

    def __exit__(self, *_exc):
        self._cls.exec = self._saved


def patch_questions():
    """The questions before something is lost: never asked (the copy is never saved)."""
    from gui.widgets import leave_guard  # pylint: disable=import-outside-toplevel
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel

    leave_guard.ask_unsaved = lambda *_a, **_k: leave_guard.DISCARD
    leave_guard.ask_project_close = lambda *_a, **_k: leave_guard.DISCARD
    leave_guard.ask_stop_calculation = lambda *_a, **_k: True
    project_mod.add_recent = lambda _path: None  # the recent list is the script's


# ---------------------------------------------------------------------------------------
# the app
# ---------------------------------------------------------------------------------------
def prepare_project(variant=None):
    """A copy of the example project in a folder of its own (``Beispielprojekt.optigeos``),
    every system's limits at the BHE inlet; ``variant(project_dict)`` may change it.
    Returns its path."""
    with open(EXAMPLE, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    for state in (data.get("arrays") or {}).values():
        if not any(value for key, value in state.items() if key not in ("options", "subsurface")):
            # an empty system (system 3): no inputs, no limits (an entry alone would count
            # as inputs: the Duplicate question would say they are replaced)
            continue
        limits = state.get("fluid_limits") if isinstance(state.get("fluid_limits"), dict) else {}
        state["fluid_limits"] = {**limits, "reference": "inlet"}
    arrays = data.get("arrays") or {}
    # the example's system 1 has no soil depth rule (an older project: the optimization
    # page then says so) and system 2 a time step of 20 h (the simulation page says it is
    # not available): today's default rule and 1 h, as a new project has them
    opt = (arrays.get("1") or {}).get("optimization")
    if isinstance(opt, dict) and not opt.get("soil_depth_mode"):
        opt["soil_depth_mode"] = "argmax"
    # an older project without a timeline gets the old defaults (system 1 from year 20):
    # every system from year 0, as a new project
    if not data.get("timeline"):
        data["timeline"] = {"1": {"start": "0", "end": "10"}, "2": {"start": "0", "end": "10"},
                            "3": {"start": "0", "end": "50"}}
    sim2 = (arrays.get("2") or {}).get("simparams")
    if isinstance(sim2, dict) and str(sim2.get("dt")) == "72000":
        sim2["dt"] = "3600"
    if variant is not None:
        variant(data)
    folder = tempfile.mkdtemp(prefix="project_", dir=Run.tmp)
    path = os.path.join(folder, SHOWN_NAME)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    return path


#: the generic web fonts of Chromium on Windows (offscreen, Qt WebEngine would take the
#: first font of the font folder for "sans-serif")
WEB_FONTS = {
    "StandardFont": "Times New Roman",
    "SerifFont": "Times New Roman",
    "SansSerifFont": "Arial",
    "FixedFont": "Consolas",
}


def set_web_fonts(profile):
    """Chromium's Windows fonts for the generic families of ``profile``'s pages."""
    from PySide6.QtWebEngineCore import QWebEngineSettings  # pylint: disable=import-outside-toplevel

    settings = profile.settings()
    for name, family in WEB_FONTS.items():
        settings.setFontFamily(getattr(QWebEngineSettings.FontFamily, name), family)


def start_app():
    """The app as ``main.main`` builds it, in :attr:`Run.lang`, 100 %, the app window shown
    at :data:`WINDOW`."""
    # pylint: disable=import-outside-toplevel
    from PySide6 import QtWebEngineWidgets  # noqa: F401  # pylint: disable=unused-import
    from PySide6.QtWidgets import QApplication

    import main as app_main
    from gui.core.ui_utils import configure_high_dpi

    configure_high_dpi()
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from database import initialize
    from gui.core import settings
    from gui.core.i18n import apply_language
    from gui.style import force_light_palette, load_style, scale_app_font, set_text_size
    from gui.widgets.window_chrome import app_icon

    app.setWindowIcon(app_icon())
    app_main.identify_web_maps()
    from PySide6.QtWebEngineCore import QWebEngineProfile
    from gui.core import web_profile

    set_web_fonts(QWebEngineProfile.defaultProfile())
    initialize()
    settings.load()
    set_web_fonts(web_profile.map_profile())
    # the language and the text size through the app's own settings
    settings.save({"language": Run.lang, "text_size": 100, "recent_projects": []})
    apply_language()
    app.setStyle("Fusion")
    force_light_palette(app)
    set_text_size(settings.text_size())
    scale_app_font(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    patch_questions()
    import gui.windows.project_window as project_window
    from gui.core.compute_bridge import ComputeBridge

    project_window.ComputeBridge = functools.partial(
        ComputeBridge, run_dir=os.path.join(Run.tmp, "runs")
    )
    from gui.windows.app_shell import AppShell

    shell = AppShell()
    shell.resize(*WINDOW)
    shell.show()
    settle(0.5)
    shell.wait_for_prewarm()
    wait_until(lambda: shell._warm_view is not None, 60)  # pylint: disable=protected-access
    settle(0.5)
    Run.app, Run.shell = app, shell
    return app, shell


def show_path(pw):
    """The project page shows :data:`SHOWN_PATH` (status bar, start page row)."""
    from gui.widgets.window_chrome import refresh_project_status  # pylint: disable=import-outside-toplevel

    pw.project_path = SHOWN_PATH
    refresh_project_status(pw)


def open_example(variant=None, shown=True):
    """Open a copy of the example project (:func:`prepare_project`) in the app window; the
    project page."""
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel

    path = prepare_project(variant)
    shell = Run.shell
    old = shell.project_page
    if old is not None:
        old._closing_confirmed = True  # pylint: disable=protected-access
    ok = shell.open_project(project_mod.load_project(path), path)
    if not ok:
        raise RuntimeError("the example project did not open")
    pw = shell.project_page
    if shown:
        show_path(pw)
    shell.resize(*WINDOW)
    settle(1.0)
    return pw


def close_project():
    """Close the open project page without its questions."""
    pw = Run.shell.project_page if Run.shell is not None else None
    if pw is not None:
        pw._closing_confirmed = True  # pylint: disable=protected-access
        pw.close()
        settle(0.3)


def overview_ready(pw, label="project map"):
    """The overview shown, its map loaded."""
    pw.show_overview()
    settle(0.5)
    wait_until(lambda: pw.map_view is not None, 10)
    settle(1.0)
    wait_for_maps(pw.overview_page, label)


# ---------------------------------------------------------------------------------------
# more helpers: dialogs shown with exec(), pop-up menus, typing, pages
# ---------------------------------------------------------------------------------------
class DialogGrab:
    """While active, ``cls.exec`` shows the dialog, calls ``action(dialog)`` (it saves the
    pictures) and closes it with ``reject`` (the dialog's own Cancel)."""

    def __init__(self, cls, action, result=0):
        self.cls, self.action, self.result = cls, action, result
        self._saved = None
        self.seen = 0

    def __enter__(self):
        self._saved = self.cls.exec
        grabber = self

        def fake(dialog):
            dialog.show()
            settle(0.6)
            grabber.seen += 1
            try:
                grabber.action(dialog)
            except Exception:  # pylint: disable=broad-exception-caught
                traceback.print_exc()
                Run.failed.append(f"{type(dialog).__name__}: picture raised")
            dialog.reject()
            settle(0.2)
            return grabber.result

        self.cls.exec = fake
        return self

    def __exit__(self, *_exc):
        self.cls.exec = self._saved


def _no_focus(dialog):
    """No text selected and no focus frame in ``dialog`` (as before the first click)."""
    from PySide6.QtWidgets import QLineEdit  # pylint: disable=import-outside-toplevel

    for edit in dialog.findChildren(QLineEdit):
        edit.deselect()
    focus = dialog.focusWidget()
    if focus is not None:
        focus.clearFocus()
    settle(0.2)


def padded(image, top=0, right=0, bottom=0, left=0):
    """``image`` with an empty margin in the colour of its top-left pixel (room for the
    callouts around a small grab)."""
    from PySide6.QtGui import QColor, QImage, QPainter  # pylint: disable=import-outside-toplevel

    out = QImage(image.width() + left + right, image.height() + top + bottom,
                 QImage.Format.Format_ARGB32)
    out.fill(QColor.fromRgba(image.pixel(1, 1)))
    painter = QPainter(out)
    painter.drawImage(left, top, image)
    painter.end()
    return out


def compose(base, popups, crop=None):
    """A grab of ``base`` with the grabs of the pop-up windows ``popups`` (menus, open
    combo lists) painted where they are on the screen; ``crop`` a rectangle of ``base``."""
    from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QPainter  # pylint: disable=import-outside-toplevel

    image = grab_image(base)
    origin = base.mapToGlobal(QPoint(0, 0))
    painter = QPainter(image)
    for popup in popups:
        top_left = popup.mapToGlobal(QPoint(0, 0)) - origin
        painter.drawImage(top_left, grab_image(popup))
    painter.end()
    if crop is not None:
        image = image.copy(crop.intersected(image.rect()))
    return image


def popup_rect(popup, base):
    """The rectangle of the pop-up window ``popup`` in the coordinates of ``base``."""
    from PySide6.QtCore import QPoint, QRect  # pylint: disable=import-outside-toplevel

    return QRect(popup.mapToGlobal(QPoint(0, 0)) - base.mapToGlobal(QPoint(0, 0)), popup.size())


def menu_item_rect(menu, action, base):
    """The rectangle of ``action`` in the open ``menu``, in the coordinates of ``base``."""
    from PySide6.QtCore import QRect  # pylint: disable=import-outside-toplevel

    geo = menu.actionGeometry(action)
    top = popup_rect(menu, base).topLeft()
    return QRect(top + geo.topLeft(), geo.size())


def type_into(edit, text):
    """Type ``text`` into the line edit ``edit`` as a user does (its textEdited fires)."""
    from PySide6.QtCore import Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtTest import QTest  # pylint: disable=import-outside-toplevel

    edit.setFocus()
    edit.selectAll()
    QTest.keyClick(edit, Qt.Key.Key_Delete)
    if text:
        QTest.keyClicks(edit, text)
    settle(0.1)


def run_js(view, script, timeout=5.0):
    """Run ``script`` in the page of ``view``; its result (None after ``timeout``)."""
    out = {}

    def done(value):
        out["value"] = value
        out["done"] = True

    view.page().runJavaScript(script, 0, done)
    wait_until(lambda: out.get("done"), timeout, 0.03)
    return out.get("value")


def dom_rect(view, selector, root):
    """The rectangle of the first visible element ``selector`` of the web page in ``view``
    (its bounding box in CSS px = widget px at 100 %), in the coordinates of ``root``;
    None when there is none."""
    from PySide6.QtCore import QRect  # pylint: disable=import-outside-toplevel

    script = (
        "(function(){var els=document.querySelectorAll(%r);"
        "for(var i=0;i<els.length;i++){var r=els[i].getBoundingClientRect();"
        "if(r.width>0&&r.height>0&&getComputedStyle(els[i]).display!=='none')"
        "return JSON.stringify([r.left,r.top,r.width,r.height]);}return '';})()" % selector
    )
    text = run_js(view, script)
    if not text:
        return None
    left, top, width, height = (round(v) for v in json.loads(text))
    origin = rect_in(view, root).topLeft()
    return QRect(origin.x() + left, origin.y() + top, width, height)


def tr_ctx(context, text):
    """``text`` translated in ``context`` (the app's own translation)."""
    from PySide6.QtCore import QCoreApplication  # pylint: disable=import-outside-toplevel

    return QCoreApplication.translate(context, text)


def current_page(pw):
    """The page the project window shows."""
    return pw.pages.currentWidget()


def system_page(pw, index):
    """Open the system page of system ``index``; the page."""
    panel = pw._panel(index)  # pylint: disable=protected-access
    panel.open_dashboard()
    settle(0.6)
    return pw._dashboards[index]  # pylint: disable=protected-access


def close_page(pw, page):
    """Close a form page without saving (its own Cancel; the questions are patched)."""
    try:
        page.reject()
    except RuntimeError:
        pass
    settle(0.4)


def shell_crop(widgets, margin=12):
    """The rectangle around ``widgets`` in the app window's coordinates."""
    return union_rect(widgets, Run.shell, margin)


# ---------------------------------------------------------------------------------------
# project variants
# ---------------------------------------------------------------------------------------
def variant_simulation(data):
    """System 1 simulated alone (system 2 not active)."""
    arrays = data["arrays"]
    arrays["1"]["options"] = {"aktiv": True, "simulation": True, "optimierung": False}
    arrays["2"]["options"] = {**arrays["2"].get("options", {}), "aktiv": False}


def variant_length(data):
    """System 1 optimized alone with the goal "Length (depth only)"."""
    arrays = data["arrays"]
    arrays["1"]["options"] = {"aktiv": True, "simulation": False, "optimierung": True}
    arrays["1"]["optimization"] = {**arrays["1"].get("optimization", {}),
                                   "goal": "Länge (nur Tiefe)"}
    arrays["2"]["options"] = {**arrays["2"].get("options", {}), "aktiv": False}


def _offset_bhe(data, index, name, east_m, north_m=0.0):
    """Move BHE ``name`` of system ``index`` to BHE-1 + (east_m, north_m)."""
    import math  # pylint: disable=import-outside-toplevel

    rows = data["arrays"][str(index)]["config"]["table_data"]
    lat0, lon0 = float(rows[0][1]), float(rows[0][2])
    for row in rows:
        if row[0] == name:
            row[1] = f"{lat0 + north_m / 111_320.0:.9f}"
            row[2] = f"{lon0 + east_m / (111_320.0 * math.cos(math.radians(lat0))):.9f}"
    # the stored initial layout no longer matches: the page says so, the run ignores it


def variant_close_pair(data):
    """System 1 simulated alone, BHE-2 3.0 m east of BHE-1 (closer than d_min)."""
    variant_simulation(data)
    _offset_bhe(data, 1, "BHE-2", 3.0)


def variant_overlap(data):
    """BHE-2 of system 1 0.1 m from BHE-1 (closer than the borehole diameter: overlapping),
    BHE-3 4 m from BHE-1 (closer than d_min); no stored initial layout (it would be
    outdated)."""
    _offset_bhe(data, 1, "BHE-2", 0.1)
    _offset_bhe(data, 1, "BHE-3", 0.0, 4.0)
    data["arrays"]["1"]["config"].pop("start_layout", None)


def _grout_key(ews, word):
    return next((k for k in (ews.get("grout") or {}) if word in k), None)


def variant_blocked(data):
    """System 1 simulated alone; its grout heat capacity is empty (an input that blocks
    the calculation)."""
    variant_simulation(data)
    ews = data["arrays"]["1"]["ews"]
    key = _grout_key(ews, "Wärmekapazität")
    if key:
        ews["grout"][key] = ""


# ---------------------------------------------------------------------------------------
# part: start
# ---------------------------------------------------------------------------------------
def _recent_with(path):
    """The start page lists ``path`` under :data:`SHOWN_PATH`."""
    from gui.core import settings  # pylint: disable=import-outside-toplevel
    from gui.windows import start_window  # pylint: disable=import-outside-toplevel

    settings.save({"recent_projects": [path]})
    original = start_window._recent_rows  # pylint: disable=protected-access

    def rows():
        out = original()
        for row in out:
            if os.path.normcase(row["path"]) == os.path.normcase(path):
                row["path"] = SHOWN_PATH
        return out

    start_window._recent_rows = rows  # pylint: disable=protected-access


EXAMPLE_META = {
    "name": "Beispiel – 25 Sonden (Garching)",
    "customer": "Testkunde GmbH",
    "address": "Garching b. München",
    "project_number": "TEST-001",
}


def part_start():
    """01 start page, 02 New project, 34 Project location, 33 Settings, 10 own map layer,
    32 / 45 Library."""
    shell = Run.shell
    start = shell.start_page
    path = prepare_project()
    _recent_with(path)
    shell.show_start()
    settle(1.0)
    if wanted(1):
        save_picture(1, grab_image(shell), root=shell, callouts=[
            Callout(1, start.card_new, "topleft"),
            Callout(2, start.card_open, "topleft"),
            Callout(3, start.recent_title, "right"),
        ])
    # 02: New project, filled in
    from gui.dialogs.new_project_dialog import NewProjectDialog  # pylint: disable=import-outside-toplevel

    if wanted(2) or wanted(34):
        dlg = NewProjectDialog(start, title=tr_ctx("StartWindow", "New project"))
        dlg.inp_name.setText(EXAMPLE_META["name"])
        dlg.inp_number.setText(EXAMPLE_META["project_number"])
        dlg.inp_customer.setText(EXAMPLE_META["customer"])
        dlg.inp_address.setText(EXAMPLE_META["address"])
        dlg.inp_lat.setText("48.262")
        dlg.inp_lon.setText("11.668")
        dlg.show()
        settle(0.8)
        _no_focus(dlg)
        if wanted(2):
            save_picture(2, grab_image(dlg), root=dlg, callouts=[
                Callout(1, dlg.inp_name, "left"),
                Callout(2, dlg.inp_lat, "left"),
                Callout(3, dlg.btn_map, "left"),
            ])
        if wanted(34):
            _location_picture(dlg)
        dlg.reject()
        dlg.deleteLater()
        settle(0.3)
    # 33 / 10: Settings
    from gui.dialogs.settings_dialog import SettingsDialog  # pylint: disable=import-outside-toplevel

    if wanted(33):
        dlg = SettingsDialog(start)
        dlg.show()
        settle(0.8)
        save_picture(33, grab_image(dlg), root=dlg, callouts=_settings_callouts(dlg))
        dlg.reject()
        dlg.deleteLater()
        settle(0.3)
    # 32 / 45: Library
    from gui.dialogs.library_dialog import LibraryDialog  # pylint: disable=import-outside-toplevel

    if wanted(32) or wanted(45):
        dlg = LibraryDialog(start)
        dlg.resize(1040, 600)
        dlg.show()
        settle(0.8)
        _fit_library_columns(dlg)
        if wanted(32):
            save_picture(32, grab_image(dlg), root=dlg, callouts=[
                Callout(1, dlg.category, "left"),
                Callout(2, dlg.btn_add, "topright"),
            ])
        if wanted(45):
            row = dlg.category.findData("templates")
            if row < 0:
                row = dlg.category.count() - 1
            dlg.category.setCurrentIndex(row)
            settle(0.5)
            _fit_library_columns(dlg)
            save_picture(45, grab_image(dlg), root=dlg)
        dlg.reject()
        dlg.deleteLater()
        settle(0.3)


def _fit_library_columns(dlg):
    """The library table's columns as wide as their texts, the last one takes the rest."""
    from PySide6.QtWidgets import QHeaderView  # pylint: disable=import-outside-toplevel

    table = dlg.table
    header = table.horizontalHeader()
    last = table.columnCount() - 1
    for column in range(last):
        table.resizeColumnToContents(column)
    header.setSectionResizeMode(last, QHeaderView.ResizeMode.Stretch)
    settle(0.3)


def _location_picture(dlg):
    """34: the Project location window (map with the pin)."""
    from gui.dialogs.location_dialog import LocationDialog  # pylint: disable=import-outside-toplevel

    loc = LocationDialog(dlg, 48.262, 11.668, search_text=EXAMPLE_META["address"])
    loc.show()
    settle(1.0)
    wait_until(lambda: loc.map.is_ready(), 20)
    wait_for_maps(loc, "Project location")
    save_picture(34, grab_image(loc), root=loc, callouts=[
        Callout(1, loc.btn_search, "top"),
        Callout(2, loc.map, "centre", dx=60, dy=-40),
        Callout(3, loc.btn_use, "top"),
    ])
    loc.reject()
    loc.deleteLater()
    settle(0.3)


def _settings_callouts(dlg):
    out = []
    from PySide6.QtWidgets import QComboBox  # pylint: disable=import-outside-toplevel

    combos = [c for c in dlg.findChildren(QComboBox) if c.isVisible()]
    combos.sort(key=lambda c: c.mapTo(dlg, c.rect().topLeft()).y())
    for n, combo in enumerate(combos[:2], start=1):
        out.append(Callout(n, combo, "right"))
    return out


def part_overview():
    """03 overview, 46 system page, 04 system menu, 35 Rename, 05 "Not saved", 38 Help menu."""
    shell = Run.shell
    pw = open_example()
    overview_ready(pw)
    if wanted(3):
        save_picture(3, grab_image(shell), root=shell, callouts=[
            Callout(1, pw._arrays_card, "topright", dx=-8),  # pylint: disable=protected-access
            Callout(2, None, "right", rect=hint_rect(pw.array1.chk_opt, shell).united(
                hint_rect(pw.array1.chk_aktiv, shell))),
            Callout(3, pw._map_card, "topright", dx=-40),  # pylint: disable=protected-access
            Callout(4, pw._duration_panel, "topright", dx=-8),  # pylint: disable=protected-access
            Callout(5, pw.btn_sum, "top"),
            Callout(6, pw.btn_calc, "top"),
            Callout(7, pw.btn_res, "top"),
            Callout(8, pw.btn_rep, "top"),
        ])
    if wanted(46):
        dash = system_page(pw, 1)
        settle(0.6)
        save_picture(46, grab_image(shell), root=shell, callouts=[
            Callout(1, dash.btn_untergrund, "topleft"),
            Callout(2, dash.btn_ews, "topleft"),
            Callout(3, dash.btn_config, "topleft"),
            Callout(4, dash.btn_last, "topleft"),
            Callout(5, dash.btn_opt if dash.btn_opt.isVisible() else dash.btn_sim_params,
                    "topleft"),
        ])
        pw.show_overview()
        settle(0.6)
    # 04: the system's menu "⋯"
    panel = pw.array1
    if wanted(4):
        from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel

        menu = panel._more_menu  # pylint: disable=protected-access
        menu.popup(panel.btn_more.mapToGlobal(QPoint(0, panel.btn_more.height())))
        settle(0.5)
        crop = union_rect([pw._arrays_card], shell, 10)  # pylint: disable=protected-access
        crop = crop.united(popup_rect(menu, shell).adjusted(-10, -10, 40, 10))
        image = compose(shell, [menu], crop)
        save_picture(4, image, root=shell, offset=crop.topLeft(), callouts=[
            Callout(1, panel.btn_more, "top"),
            Callout(2, None, "right", rect=menu_item_rect(menu, panel.act_rename, shell)),
        ])
        menu.hide()
        settle(0.3)
    # 35: Rename
    if wanted(35):
        _rename_picture(pw)
    # 05: "Not saved" after a change (shown as for a restored recovery copy: the file is
    # never saved here)
    if wanted(5):
        pw._restored = True  # pylint: disable=protected-access
        pw._sync_unsaved()  # pylint: disable=protected-access
        settle(0.3)
        bar = pw._header_bar  # pylint: disable=protected-access
        crop = union_rect([bar], shell, 8)
        save_picture(5, grab_image(shell).copy(crop), root=shell, offset=crop.topLeft(),
                     callouts=[Callout(1, pw._unsaved_badge, "bottom"),  # pylint: disable=protected-access
                               Callout(2, pw.btn_save, "bottom")])
    # 38: Help menu
    if wanted(38):
        _help_menu_picture(pw)


def _rename_picture(pw):
    """35: the Rename question (cancelled)."""
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QInputDialog  # pylint: disable=import-outside-toplevel

    saved = project_window.QInputDialog

    class _Input:
        @staticmethod
        def getText(parent, title, label, *args, text="", **kwargs):  # noqa: N802
            """QInputDialog.getText: the dialog shown and grabbed, then cancelled."""
            del args, kwargs
            dlg = QInputDialog(parent)
            dlg.setWindowTitle(title)
            dlg.setLabelText(label)
            dlg.setTextValue(tr_text("Erdwärmesonden Nord", "BHE field north"))
            dlg.show()
            settle(0.5)
            dlg.adjustSize()
            settle(0.2)
            save_picture(35, grab_image(dlg), root=dlg)
            dlg.reject()
            dlg.deleteLater()
            del text
            return "", False

    project_window.QInputDialog = _Input
    try:
        pw.rename_system(1)
    finally:
        project_window.QInputDialog = saved
    settle(0.3)


def _help_menu_picture(pw):
    """38: the Help menu with "User manual (PDF)"."""
    from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel

    shell = Run.shell
    menus = getattr(pw, "_chrome_menus", [])
    menu = next((m for m, title in menus if title == "&Help"), None)
    if menu is None:
        Run.failed.append("38 help menu: not found")
        return
    bar = pw.menuBar()
    geo = bar.actionGeometry(menu.menuAction())
    bar.setActiveAction(menu.menuAction())
    settle(0.3)
    if not menu.isVisible():
        menu.popup(bar.mapToGlobal(QPoint(geo.left(), geo.bottom() + 1)))
    settle(0.5)
    crop = popup_rect(menu, shell).united(rect_in(bar, shell)).adjusted(0, 0, 60, 12)
    crop.setRight(min(crop.right(), popup_rect(menu, shell).right() + 220))
    crop.setLeft(0)
    pdf_action = next((a for a in menu.actions() if "(PDF)" in a.text()), None)
    callouts = []
    if pdf_action is not None:
        callouts.append(Callout(1, None, "right", rect=menu_item_rect(menu, pdf_action, shell)))
    save_picture(38, compose(shell, [menu], crop), root=shell, offset=crop.topLeft(),
                 callouts=callouts)
    menu.hide()
    bar.setActiveAction(None)
    settle(0.2)


# ---------------------------------------------------------------------------------------
# part: config
# ---------------------------------------------------------------------------------------
def _config_page(pw, index=1):
    dash = system_page(pw, index)
    dash.open_config_dialog()
    settle(1.0)
    page = dash.config_dialog
    wait_until(lambda: page.map_view_2d.width() > 100, 10)
    settle(1.0)
    wait_until(lambda: run_js(page.map_view_2d, "!!(window.OG && window.L)") is True, 20)
    wait_for_maps(page, "System configuration")
    return dash, page


def part_config():
    """06 System configuration, 07 layout editor, 09 templates / maximum in area,
    08 table with an overlap marked."""
    shell = Run.shell
    pw = open_example()
    overview_ready(pw)
    dash, page = _config_page(pw, 1)
    if wanted(6):
        layers = dom_rect(page.map_view_2d, ".og-layers", shell)
        save_picture(6, grab_image(shell), root=shell, callouts=[
            Callout(1, page.left_panel, "topright", dx=-6),
            Callout(2, None, "left", rect=layers) if layers is not None
            else Callout(2, page.map_view_2d, "topright", dx=-60, dy=40),
            Callout(3, page.table, "topright", dx=-8),
            Callout(4, page.inp_dmin, "right", dx=30),
        ])
    if wanted(7):
        page.start_layout_edit()
        settle(1.5)
        wait_for_maps(page, "layout editor")
        tools = dom_rect(page.map_view_2d, ".og-tools", shell)
        save_picture(7, grab_image(shell), root=shell,
                     callouts=[Callout(1, None, "right", rect=tools)] if tools else None)
        run_js(page.map_view_2d, "OG.finish && OG.finish();")
        settle(1.0)
        if page._editing:  # pylint: disable=protected-access
            page._exit_layout_edit()  # pylint: disable=protected-access
        settle(1.0)
    if wanted(9):
        page.start_template_edit()
        settle(1.5)
        run_js(page.map_view_2d, "OG.setTemplate && OG.setTemplate('max');")
        ready = ("!!(window.OG && OG.maxResult && document.querySelector('.og-tpl-calc') "
                 "&& !document.querySelector('.og-tpl-calc').disabled)")
        wait_until(lambda: run_js(page.map_view_2d, ready) is True, 60)
        settle(2.0)
        wait_for_maps(page, "layout templates")
        box = dom_rect(page.map_view_2d, ".og-tpl", shell)
        wide = dom_rect(page.map_view_2d, ".og-tpl-kind.og-wide", shell)
        callouts = []
        if box is not None:
            callouts.append(Callout(1, None, "topright", rect=box))
        if wide is not None:
            callouts.append(Callout(2, None, "right", rect=wide))
        save_picture(9, grab_image(shell), root=shell, callouts=callouts)
        run_js(page.map_view_2d, "window.OG && (OG.template.kind = OG.template.kind);")
        close_page(pw, page)
    else:
        close_page(pw, page)
    if wanted(8):
        pw2 = open_example(variant_overlap)
        overview_ready(pw2)
        _dash2, page2 = _config_page(pw2, 1)
        settle(1.0)
        # the map zoomed to BHE-1 (the overlapping pair and the close BHE-3)
        run_js(page2.map_view_2d, "OG.map.setView(OG.bhes[0].ll, 20, {animate: false});")
        settle(1.0)
        wait_for_maps(page2, "overlapping BHEs")
        page2.left_scroll.ensureWidgetVisible(page2.lbl_close, 0, 40)
        page2.table.scrollToTop()
        settle(0.5)
        rows = union_rect([page2.table.viewport()], shell)
        row_h = page2.table.rowHeight(0)
        rows.setHeight(3 * row_h)
        rows.translate(0, page2.table.rowViewportPosition(0))
        save_picture(8, grab_image(shell), root=shell, callouts=[
            Callout(1, None, "left", rect=rows, box=True),
            Callout(2, page2.lbl_close, "right", dx=4) if page2.lbl_close.isVisible()
            else Callout(2, page2.inp_dmin, "right", dx=30),
            Callout(3, page2.map_view_2d, "centre", dx=36, dy=-36),
        ])
        close_page(pw2, page2)


# ---------------------------------------------------------------------------------------
# part: subsurface
# ---------------------------------------------------------------------------------------
def _subsurface_page(pw, index=1):
    dash = system_page(pw, index)
    dash.open_subsurface_dialog()
    settle(1.2)
    return dash, dash.subsurface_dialog


def page_content(page):
    """The scrolled content of a form page (the scroll area around the whole form), or None
    when the page does not scroll: a grab of it shows the whole page."""
    from PySide6.QtWidgets import QScrollArea  # pylint: disable=import-outside-toplevel

    layout = page.layout()
    item = layout.itemAt(0) if layout is not None and layout.count() else None
    scroll = item.widget() if item is not None else None
    if not isinstance(scroll, QScrollArea) or scroll.widget() is None:
        return None
    if scroll.verticalScrollBar().maximum() <= 0:
        return None
    return scroll.widget()


def page_root(page):
    """What a picture of ``page`` grabs: its whole content when it scrolls, else the app
    window."""
    return page_content(page) or Run.shell


def part_subsurface():
    """11 Subsurface page, 39 layer table pop-up, 12 profile menu, 13 ground temperature,
    14 groundwater block."""
    from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel

    pw = open_example()
    overview_ready(pw)
    _dash, page = _subsurface_page(pw, 1)
    root = page_root(page)
    side = page._side_card  # pylint: disable=protected-access
    if wanted(11):
        save_picture(11, grab_image(root), root=root, callouts=[
            Callout(1, page._lib_card, "topright", dx=-8),  # pylint: disable=protected-access
            Callout(2, page.profile, "topright", dx=-8),
            Callout(3, page.btn_strat_table, "bottom"),
            Callout(4, page.btn_tlog_table, "topleft"),
            Callout(5, page.chk_gw, "left"),
            Callout(6, page.inp_qgeo, "right"),
        ])
    if wanted(39):
        from gui.dialogs.table_popup import _TablePopup  # pylint: disable=import-outside-toplevel

        def take(dialog):
            settle(0.4)
            _no_focus(dialog)
            save_picture(39, grab_image(dialog), root=dialog)

        with DialogGrab(_TablePopup, take):
            page._open_strat_table()  # pylint: disable=protected-access
        settle(0.3)
    if wanted(12):
        profile = page.profile
        top = profile.layer_top(1)
        bottom = float(profile.layers[1]["depth"])
        y = int(profile._y_of((top + bottom) / 2))  # pylint: disable=protected-access
        x = profile.width() // 3
        menu = profile.context_menu(QPoint(x, y))
        menu.popup(profile.mapToGlobal(QPoint(x, y)))
        settle(0.5)
        crop = union_rect([profile], root, 10).united(
            popup_rect(menu, root).adjusted(-10, -10, 10, 10))
        save_picture(12, compose(root, [menu], crop), root=root, offset=crop.topLeft())
        menu.hide()
        settle(0.2)
    side_rect = rect_in(side, root)
    if wanted(13):
        rect = union_rect([page.inp_ref_depth, page.inp_t0, page.inp_qgeo, page.lbl_gradient],
                          root, 0)
        crop = rect.adjusted(0, -40, 0, 10)
        crop.setLeft(side_rect.left())
        crop.setRight(side_rect.right())
        crop = crop.intersected(side_rect)
        save_picture(13, grab_image(root).copy(crop), root=root, offset=crop.topLeft(),
                     callouts=[Callout(1, page.inp_t0, "topleft"),
                               Callout(2, page.inp_qgeo, "topright")])
    if wanted(14):
        type_into(page.inp_kf, "5e-3")
        type_into(page.inp_i, "0.003")
        page.inp_i.clearFocus()
        settle(0.6)
        crop = union_rect([page.chk_gw, page.gw_flow], root, 10)
        crop.setLeft(max(crop.left(), side_rect.left()))
        crop.setRight(side_rect.right() + 36)  # room for the callouts right of the card
        right_of = side_rect.right() + 4  # the callouts in that room

        def at_row(number, widget):
            row = rect_in(widget, root)
            row.setLeft(right_of - 20)
            row.setRight(right_of - 1)
            return Callout(number, None, "right", rect=row)

        # batch P2: every layer of the example is marked as aquifer, so the aquifer note is
        # hidden; callout 4 marks the line q = k_f · i → v
        note_label = page.lbl_kf
        save_picture(14, grab_image(root).copy(crop), root=root, offset=crop.topLeft(),
                     callouts=[at_row(1, page.inp_adv_v), at_row(2, page.inp_kf),
                               at_row(3, page.inp_adv_dir), at_row(4, note_label)])
    close_page(pw, page)


# ---------------------------------------------------------------------------------------
# part: forms
# ---------------------------------------------------------------------------------------
def ancestor(widget, names):
    """The nearest parent of ``widget`` whose object name is one of ``names`` (None)."""
    parent = widget.parentWidget() if widget is not None else None
    while parent is not None:
        if parent.objectName() in names:
            return parent
        parent = parent.parentWidget()
    return None


def tall_shell(page, extra=40):
    """Make the app window as tall as ``page`` needs so it does not scroll (at most
    2400 px); returns the height before."""
    before = Run.shell.height()
    content = page_content(page)
    if content is None:
        return before
    scroll = content.parentWidget().parentWidget()
    need = before + content.height() - scroll.viewport().height() + extra
    Run.shell.resize(WINDOW[0], min(max(need, before), 2400))
    settle(0.8)
    return before


def part_forms():
    """15 BHE page with an empty field, 40 BHE page of a new system, 17 template window,
    16 demand window, 18 conversion card, 19 simulation parameters, 20 optimization
    settings."""
    shell = Run.shell
    pw = open_example()
    overview_ready(pw)
    if wanted(15):
        dash = system_page(pw, 1)
        dash.open_ews_dialog()
        settle(1.0)
        page = dash.ews_dialog
        key = next((k for k in page.inputs_grout
                    if "Wärmekapazität" in k or "capacity" in k.lower()), None)
        edit = page.inputs_grout[key] if key else next(iter(page.inputs_grout.values()))
        type_into(edit, "")
        edit.clearFocus()
        settle(0.6)
        root = page_root(page)
        card = ancestor(edit, ("hpCard",)) or edit
        crop = union_rect([card], root, 8)
        save_picture(15, grab_image(root).copy(crop), root=root, offset=crop.topLeft(),
                     callouts=[Callout(1, edit, "right", box=True, dx=72)])
        close_page(pw, page)
        pw.show_overview()
        settle(0.4)
    if wanted(40):
        pw.array3.chk_aktiv.setChecked(True)
        settle(0.4)
        dash = system_page(pw, 3)
        dash.open_ews_dialog()
        settle(1.0)
        page = dash.ews_dialog
        before = tall_shell(page)
        save_picture(40, grab_image(shell), root=shell)
        shell.resize(WINDOW[0], before)
        settle(0.4)
        close_page(pw, page)
        pw.show_overview()
        pw.array3.chk_aktiv.setChecked(False)
        settle(0.4)
    if wanted(16) or wanted(17) or wanted(18):
        _demand_pictures(pw)
    if wanted(19):
        dash = system_page(pw, 2)
        dash.open_simparams_dialog()
        settle(1.0)
        page = dash.simparams_dialog
        block = page.fluid_block
        root = page_root(page)
        save_picture(19, grab_image(root), root=root, callouts=[
            Callout(1, block.cmb_reference, "right"),
        ])
        close_page(pw, page)
        pw.show_overview()
        settle(0.4)
    if wanted(20):
        dash = system_page(pw, 1)
        dash.open_optimization_dialog()
        settle(1.0)
        page = dash._opt_dialog  # pylint: disable=protected-access
        root = page_root(page)
        save_picture(20, grab_image(root), root=root)
        close_page(pw, page)


def _demand_pictures(pw):
    """17 the template window (building load, residential curve), then the demand window
    with that template applied: 16 the window with the monthly table, 18 the conversion
    card (no cooling, hot water, peaks include hot water)."""
    import gui.dialogs.demand_dialog as demand_dialog  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QDialog, QMessageBox  # pylint: disable=import-outside-toplevel

    shell = Run.shell
    dash = system_page(pw, 1)
    dash.open_demand_dialog()
    settle(1.5)
    page = dash.demand_dialog
    template_cls = demand_dialog.TemplateDialog
    original_exec = template_cls.exec

    # the class's own exec is replaced (a subclass would change the translation context)
    def fake_exec(self):
        if True:  # pylint: disable=using-constant-test  # the body of the dialog's exec
            self.rad_building.setChecked(True)
            self.cmb_curve.setCurrentIndex(max(0, self.cmb_curve.findText(
                tr_ctx("LoadTemplates", "Residential building"))))
            self.inp_heat.setText("120")
            self.inp_cool.setText("0")
            self.inp_heat_peak.setText("60")
            self.show()
            settle(0.5)
            hint = self.sizeHint()
            self.resize(max(self.width(), hint.width()), max(self.height(), hint.height()))
            settle(0.5)
            _no_focus(self)
            if wanted(17):
                save_picture(17, grab_image(self), root=self, callouts=[
                    Callout(1, self.rad_building, "left"),
                    Callout(2, self.cmb_curve, "right"),
                    Callout(3, self.inp_heat, "right"),
                    Callout(4, self.tbl_dist, "topright"),
                ])
            self._accept()  # pylint: disable=protected-access  # Apply
            settle(0.3)
            return int(QDialog.DialogCode.Accepted) if self.result is not None else 0

    saved_info = QMessageBox.information
    template_cls.exec = fake_exec
    QMessageBox.information = staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Ok)
    try:
        page.import_from_template()
    finally:
        template_cls.exec = original_exec
        QMessageBox.information = saved_info
    settle(1.0)
    # hot water: 15 MWh/a, its own COP (the heating peaks include it: the default)
    page.chk_dhw.setChecked(True)
    settle(0.5)
    if not page.chk_peak_dhw.isChecked():
        page.chk_peak_dhw.setChecked(True)
    page.btn_show_both.setChecked(True)
    settle(0.3)
    if not page.btn_table.isChecked():
        page.btn_table.click()
    settle(1.2)
    if wanted(16):
        root = page_root(page)
        save_picture(16, grab_image(root), root=root)
    if wanted(18):
        card = ancestor(page.chk_dhw, ("demandCard",))
        if card is None:
            Run.failed.append("18: the conversion card was not found")
        else:
            from PySide6.QtWidgets import QRadioButton  # pylint: disable=import-outside-toplevel

            radios = [r for r in card.findChildren(QRadioButton) if r.isVisible()]
            radios.sort(key=lambda r: r.mapTo(card, r.rect().topLeft()).y())
            callouts = [Callout(2, None, "right", rect=hint_rect(page.chk_dhw, card)),
                        Callout(3, page.chk_peak_dhw, "left")]
            from PySide6.QtWidgets import QLabel  # pylint: disable=import-outside-toplevel

            none_text = tr_ctx("ThermalDemandDialog", "No cooling")
            label = next((w for w in card.findChildren(QLabel) if w.text() == none_text), None)
            if label is not None:
                callouts.insert(0, Callout(1, None, "right", rect=hint_rect(label, card)))
            elif radios:
                callouts.insert(0, Callout(1, None, "right", rect=hint_rect(radios[0], card)))
            save_picture(18, grab_image(card), root=card, callouts=callouts)
    close_page(pw, page)
    pw.show_overview()
    settle(0.4)


# ---------------------------------------------------------------------------------------
# part: checks
# ---------------------------------------------------------------------------------------
def part_checks():
    """21 Summary with a blocking input, 22 blocked start, 41 Summary card, 42 BHE distance
    question, 24 error message with "Show details"."""
    from gui.dialogs.summary_dialog import ProjectSummaryDialog  # pylint: disable=import-outside-toplevel

    shell = Run.shell
    pw = open_example(variant_blocked)
    overview_ready(pw)
    pw._sync_action_buttons()  # pylint: disable=protected-access
    settle(0.5)
    if wanted(41):
        from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel

        bar = pw._footer_bar  # pylint: disable=protected-access
        area = rect_in(bar, shell)  # grabbed from the app window: with its background
        image = padded(grab_image(shell, area), top=28)
        save_picture(41, image, root=shell, offset=area.topLeft() - QPoint(0, 28),
                     callouts=[Callout(1, pw.btn_sum, "top"), Callout(2, pw.btn_calc, "top")])
    if wanted(22):
        with BoxGrab(22, button=tr_ctx("ProjectWindow", "Close")):
            pw._on_calc_clicked()  # pylint: disable=protected-access
            settle(0.5)
    if wanted(21):
        problems = []  # batch P3: the blocked Calculation card names no reasons

        def take(dialog):
            from PySide6.QtWidgets import QLabel, QScrollArea  # pylint: disable=import-outside-toplevel

            dialog.resize(1100, 760)
            settle(0.8)
            # the row of the input that blocks, in view
            wanted_text = problems[0][2] if problems else ""
            label = next((w for w in dialog.findChildren(QLabel)
                          if len(w.text()) > 15 and w.text() in wanted_text), None)
            scroll = next((a for a in dialog.findChildren(QScrollArea) if a.isVisible()), None)
            if label is not None and scroll is not None:
                scroll.ensureWidgetVisible(label, 0, 200)
                settle(0.4)
            callouts = [Callout(1, label, "left")] if label is not None else []
            save_picture(21, grab_image(dialog), root=dialog, callouts=callouts)

        with DialogGrab(ProjectSummaryDialog, take):
            pw._open_summary()  # pylint: disable=protected-access
        settle(0.4)
    if wanted(42):
        pw = open_example(variant_close_pair)
        overview_ready(pw)
        with BoxGrab(42, button=tr_ctx("ProjectWindow", "Cancel")):
            pw._start_calculation()  # pylint: disable=protected-access
            settle(0.5)
    if wanted(24):
        pw = open_example(variant_simulation)
        overview_ready(pw)
        from gui.core import gui_adapter  # pylint: disable=import-outside-toplevel

        original = gui_adapter.build_simulation_config_for_array

        def broken(*args, **kwargs):
            cfg, notes = original(*args, **kwargs)
            key = next(k for k in cfg.parameters["fluid"] if "flow" in k)
            cfg.parameters["fluid"][key] = "-1 kg/s"  # a volume flow the run refuses
            return cfg, notes

        gui_adapter.build_simulation_config_for_array = broken
        try:
            with BoxGrab(24, button=None) as grabber:
                pw._start_calculation()  # pylint: disable=protected-access
                wait_until(lambda: grabber.boxes, 90)
                settle(0.5)
        finally:
            gui_adapter.build_simulation_config_for_array = original


# ---------------------------------------------------------------------------------------
# part: sim
# ---------------------------------------------------------------------------------------
def _wait_results(pw, cls, timeout=150):
    started = time.perf_counter()
    ok = wait_until(lambda: isinstance(current_page(pw), cls), timeout, 0.2)
    print(f"      run finished in {time.perf_counter() - started:.0f} s", flush=True)
    return current_page(pw) if ok else None


def part_sim():
    """25 Simulation results, 47 key figures, 29 permit test, 28 last-year chart, 26 / 48
    ground temperature map T / ΔT, 44 Results and borehole layout, 30 report window, 31
    report pages."""
    from gui.dialogs.results_dialog import ResultsDialog  # pylint: disable=import-outside-toplevel
    from gui.dialogs.opt_results_dialog import OptResultsDialog  # pylint: disable=import-outside-toplevel

    shell = Run.shell
    pw = open_example(variant_simulation)
    overview_ready(pw)
    pw._start_calculation()  # pylint: disable=protected-access
    res = _wait_results(pw, ResultsDialog)
    if res is None:
        Run.failed.append("sim: no results page")
        return
    settle(1.5)
    if wanted(25):
        bar = res.tabs.tabBar()
        soil_tab = bar.tabRect(1).translated(bar.mapTo(shell, bar.rect().topLeft()))
        save_picture(25, grab_image(shell), root=shell, callouts=[
            Callout(1, res.left_panel, "topright", dx=-10),
            Callout(2, res._lbl_period, "left"),  # pylint: disable=protected-access
            Callout(3, None, "right", rect=soil_tab),
        ])
    if wanted(29) or wanted(47):
        res.btn_permit.click()
        settle(0.6)
        # the key figures column as a whole (it scrolls on its own beside the chart)
        column = res._left_holder  # pylint: disable=protected-access
        if wanted(47):
            save_picture(47, grab_image(column), root=column, callouts=[
                Callout(1, res.btn_permit, "topright"),
            ])
        if wanted(29):
            rect = rect_in(res.btn_permit, column).adjusted(-14, -14, 14, 14)
            save_picture(29, grab_image(column).copy(rect.intersected(column.rect())))
    if wanted(28):
        res.cb_zeitraum.setCurrentIndex(1)
        settle(1.5)
        crop = union_rect([res.tabs], shell, 6)
        save_picture(28, grab_image(shell).copy(crop), root=shell, offset=crop.topLeft())
        res.cb_zeitraum.setCurrentIndex(0)
        settle(0.8)
    if wanted(26) or wanted(48):
        from gui.dialogs.results_dialog import SoilMapPanel  # pylint: disable=import-outside-toplevel

        res.tabs.setCurrentIndex(1)
        settle(2.0)
        for panel in [p for p in res.findChildren(SoilMapPanel) if p.isVisible()]:
            _wait_soil_map(panel)
        if wanted(26):
            panel = next((p for p in res.findChildren(SoilMapPanel) if p.isVisible()), None)
            callouts = []
            if panel is not None:
                callouts = [Callout(1, panel.cmb_quantity, "left")]
            save_picture(26, grab_image(shell), root=shell, callouts=callouts)
        if wanted(48):
            panel = res.findChild(type(res).__mro__[0], "") if False else None
            from gui.dialogs.results_dialog import SoilMapPanel  # pylint: disable=import-outside-toplevel

            panels = [p for p in res.findChildren(SoilMapPanel) if p.isVisible()]
            if panels:
                combo = panels[0].cmb_quantity
                combo.setCurrentIndex(max(0, combo.count() - 1))
                settle(2.0)
                _wait_soil_map(panels[0])
                save_picture(48, grab_image(shell), root=shell, callouts=[
                    Callout(1, combo, "left")])
                combo.setCurrentIndex(0)
                settle(1.0)
        res.tabs.setCurrentIndex(0)
        settle(0.5)
    if wanted(44):
        pw.show_overview()
        settle(0.5)
        pw.btn_res.click()
        settle(1.5)
        page = current_page(pw)
        if isinstance(page, OptResultsDialog):
            wait_for_maps(page, "Results and borehole layout")
            save_picture(44, grab_image(shell), root=shell)
            page.done(0)
            settle(0.5)
    if wanted(30) or wanted(31):
        pw.show_overview()
        settle(0.5)
        pw._open_report()  # pylint: disable=protected-access
        settle(1.0)
        rep = current_page(pw)
        wait_until(lambda: getattr(rep, "_pdf", None) is not None, 90, 0.3)
        settle(2.0)
        if wanted(30):
            save_picture(30, grab_image(shell), root=shell)
        if wanted(31) and getattr(rep, "_pdf", None) is not None:
            save_picture(31, report_pages(rep._pdf[1], 2))  # pylint: disable=protected-access


def _wait_soil_map(panel, timeout=30):
    """Wait until the ground temperature map ``panel`` has drawn its map and, with the
    background switched on, its background image (a note when the background is missing)."""
    controls = getattr(panel, "controls", None)
    busy = getattr(controls, "busy", None)
    if callable(busy):
        wait_until(lambda: not busy(), timeout, 0.2)
    settle(1.0)
    if getattr(panel, "_background", False):
        ok = wait_until(lambda: getattr(panel, "_image", None) is not None, timeout, 0.2)
        if not ok:
            note("ground temperature map: no background image (no network?)")
    settle(1.0)


def report_pages(data, count=2, width=760):
    """The first ``count`` pages of the PDF ``data`` side by side (rendered by QtPdf)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSize  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QColor, QImage, QPainter, QPen  # pylint: disable=import-outside-toplevel
    from PySide6.QtPdf import QPdfDocument  # pylint: disable=import-outside-toplevel

    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    doc = QPdfDocument()
    doc.load(buffer)
    wait_until(lambda: doc.status() == QPdfDocument.Status.Ready, 10)
    pages = min(count, doc.pageCount())
    size = doc.pagePointSize(0)
    height = round(width * size.height() / size.width())
    gap = 24
    out = QImage(pages * width + (pages + 1) * gap, height + 2 * gap, QImage.Format.Format_ARGB32)
    out.fill(QColor("#3A3F46"))
    painter = QPainter(out)
    for page in range(pages):
        image = doc.render(page, QSize(width, height))
        x = gap + page * (width + gap)
        painter.fillRect(x, gap, width, height, QColor("#FFFFFF"))  # the paper
        painter.drawImage(QPoint(x, gap), image)
        painter.setPen(QPen(QColor("#20242A"), 1))
        painter.drawRect(x, gap, width - 1, height - 1)
    painter.end()
    doc.close()
    return out


# ---------------------------------------------------------------------------------------
# part: opt
# ---------------------------------------------------------------------------------------
def part_opt():
    """23 Optimization in progress, 27 Optimization results with "Adopt into the project",
    43 the Adopt question."""
    from gui.dialogs.optimization_dialog import OptimizationDialog  # pylint: disable=import-outside-toplevel
    from gui.dialogs.opt_results_dialog import OptResultsDialog  # pylint: disable=import-outside-toplevel

    shell = Run.shell
    pw = open_example(variant_length)
    overview_ready(pw)
    started = time.perf_counter()
    pw._start_calculation()  # pylint: disable=protected-access
    wait_until(lambda: isinstance(current_page(pw), OptimizationDialog), 30, 0.1)
    live = current_page(pw)
    if not isinstance(live, OptimizationDialog):
        Run.failed.append("opt: no live optimization page")
        return
    # in progress: a few iterations in
    wait_until(lambda: len(live._iters) >= 3 or not live.is_running(), 120, 0.1)  # pylint: disable=protected-access
    settle(0.8)
    if wanted(23):
        if not live.is_running():
            note("23: the optimization ended before the picture; it shows the finished run")
        save_picture(23, grab_image(shell), root=shell)
    wait_until(lambda: not live.is_running(), 150, 0.2)
    print(f"      optimization finished in {time.perf_counter() - started:.0f} s", flush=True)
    wait_until(lambda: pw._final_sim is None, 120, 0.2)  # pylint: disable=protected-access
    settle(1.0)
    if wanted(49):
        save_picture(49, grab_image(shell), root=shell)
    pw.show_overview()
    settle(0.5)
    pw._open_results()  # pylint: disable=protected-access
    settle(1.5)
    page = current_page(pw)
    if not isinstance(page, OptResultsDialog):
        Run.failed.append("opt: no results page")
        return
    wait_for_maps(page, "Optimization results")
    settle(1.0)
    if wanted(27):
        from PySide6.QtWidgets import QScrollArea  # pylint: disable=import-outside-toplevel

        callouts = []
        if page.btn_adopt is not None:
            # the summary card scrolls on its own: the Adopt button in view
            parent = page.btn_adopt.parentWidget()
            while parent is not None and not isinstance(parent, QScrollArea):
                parent = parent.parentWidget()
            if parent is not None:
                parent.ensureWidgetVisible(page.btn_adopt, 0, 60)
                settle(0.5)
            callouts.append(Callout(1, page.btn_adopt, "left", box=True))
        save_picture(27, grab_image(shell), root=shell, callouts=callouts)
    if wanted(43) and page.btn_adopt is not None:
        with BoxGrab(43, button=tr_ctx("ProjectWindow", "Cancel")):
            page.btn_adopt.click()
            settle(0.6)


PART_FUNCTIONS = {
    "start": part_start,
    "overview": part_overview,
    "config": part_config,
    "subsurface": part_subsurface,
    "forms": part_forms,
    "checks": part_checks,
    "sim": part_sim,
    "opt": part_opt,
}


# ---------------------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------------------
def write_manifest():
    """``docs/manual/pdf/img/manifest.json`` from :data:`PICTURES` and the files there."""
    entries = []
    for pic in sorted(PICTURES, key=lambda p: p["no"]):
        file_name = f"{pic['no']:02d}_{pic['name']}.png"
        sizes = {}
        for lang in ("de", "en"):
            path = os.path.join(IMG_DIR, lang, file_name)
            if os.path.isfile(path):
                try:
                    from PIL import Image  # pylint: disable=import-outside-toplevel

                    with Image.open(path) as image:
                        sizes[lang] = [image.width, image.height]
                except OSError:
                    pass
        entries.append(
            {
                "no": pic["no"],
                "file": file_name,
                "chapter": pic["chapter"],
                "title_de": pic["title_de"],
                "title_en": pic["title_en"],
                "shows": pic["shows"],
                "callouts": pic["callouts"],
                "size_px": sizes,
            }
        )
    os.makedirs(IMG_DIR, exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8", newline="\r\n") as handle:
        json.dump({"path": "img/<lang>/<file>", "pictures": entries}, handle,
                  ensure_ascii=False, indent=2)
        handle.write("\n")


# ---------------------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------------------
def _args(argv):
    if not argv or argv[0] not in ("de", "en"):
        raise SystemExit("usage: make_screenshots.py <de|en> [--part a,b] [--only 1,2] [--list]")
    lang = argv[0]
    parts = list(PARTS)
    if "--part" in argv:
        parts = [p.strip() for p in argv[argv.index("--part") + 1].split(",") if p.strip()]
        unknown = [p for p in parts if p not in PARTS]
        if unknown:
            raise SystemExit(f"unknown part(s) {unknown}; choose from {PARTS}")
    only = None
    if "--only" in argv:
        only = {int(n) for n in argv[argv.index("--only") + 1].split(",") if n.strip()}
    return lang, parts, only


TMP_PREFIX = "optigeos_shots_"


def _remove_stale_temp(age_s=600, prefix=TMP_PREFIX):
    """Remove the temporary folders (names starting with ``prefix``) of earlier runs, last
    changed ``age_s`` ago or more (Qt WebEngine keeps its profile files locked until the
    process has ended, so a run cannot remove its own folder fully)."""
    base = tempfile.gettempdir()
    now = time.time()
    for name in os.listdir(base):
        path = os.path.join(base, name)
        if name.startswith(prefix) and os.path.isdir(path):
            try:
                if now - os.path.getmtime(path) > age_s:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                pass


def run_part(lang, part, only):
    """One part in this process; exit code 0 / 1."""
    Run.lang = lang
    Run.only = only
    _remove_stale_temp()
    Run.tmp = tempfile.mkdtemp(prefix=f"{TMP_PREFIX}{lang}_{part}_")
    _setup_environment(Run.tmp)
    Run.out_dir = os.path.join(IMG_DIR, lang)
    os.makedirs(Run.out_dir, exist_ok=True)
    started = time.perf_counter()
    print(f"\n== {lang} / {part}", flush=True)
    code = 0
    try:
        start_app()
        PART_FUNCTIONS[part]()
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        Run.failed.append(f"{part}: raised")
        code = 1
    finally:
        try:
            close_project()
            if Run.shell is not None:
                Run.shell.close()
                settle(0.3)
        except Exception:  # pylint: disable=broad-exception-caught
            traceback.print_exc()
    write_manifest()
    print(f"-- {part}: {len(Run.made)} picture(s) in {time.perf_counter() - started:.0f} s",
          flush=True)
    for text in Run.notes:
        print("   note: " + text, flush=True)
    if Run.failed:
        code = 1
        for text in Run.failed:
            print("   FAIL: " + text, flush=True)
    shutil.rmtree(Run.tmp, ignore_errors=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # pylint: disable=protected-access  # Qt WebEngine may crash at teardown


def main(argv):
    """Make the pictures of the parts asked for (each part a process of its own)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    os.environ["PYTHONIOENCODING"] = "utf-8"
    lang, parts, only = _args(argv)
    if "--list" in argv:
        for pic in sorted(PICTURES, key=lambda p: p["no"]):
            print(f"{pic['no']:02d}_{pic['name']:<28} ch. {pic['chapter']:<6} {pic['title_en']}")
        return 0
    if len(parts) == 1:
        run_part(lang, parts[0], only)
        return 0  # not reached
    # every part in a process of its own (each < 5 min; a crash ends one part only)
    code = 0
    for part in parts:
        cmd = [sys.executable, "-B", os.path.abspath(__file__), lang, "--part", part]
        if only is not None:
            cmd += ["--only", ",".join(str(n) for n in sorted(only))]
        with subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace") as child:
            done = failed = False
            for line in child.stdout:
                print(line, end="", flush=True)
                done = done or line.startswith(f"-- {part}: ")
                failed = failed or line.startswith(("   FAIL:", "FAIL  "))
            returncode = child.wait()
        if failed or not done:
            print(f"FAIL  part {part}: exit {returncode}", flush=True)
            code = 1
        elif returncode != 0:
            # Qt WebEngine may crash while the process ends, after every picture is saved
            print(f"note  part {part}: exit {returncode} after its pictures were saved "
                  "(Qt WebEngine at teardown)", flush=True)
    write_manifest()
    _remove_stale_temp(age_s=0, prefix=f"{TMP_PREFIX}{lang}_")  # the parts' (ended) folders
    return code


# ---------------------------------------------------------------------------------------
# the pictures
# ---------------------------------------------------------------------------------------
_PICTURE_TABLE = [
    # _pic(no, name, chapter, title (en), title (de), what it shows (en),
    #      [(callout number, label (en), label (de)), ...])
    _pic(
        1, "start_page", "2",
        "Start page with recent projects",
        "Startseite mit zuletzt verwendeten Projekten",
        "The start page in the app window (1440 x 900): the welcome banner with the cards 'New "
        "project' and 'Open project'; below 'Recent projects' with one row: Beispiel – 25 Sonden"
        " (Garching), client Testkunde GmbH, location 48.2620, 11.6680, last modified (the date "
        "of the run), button 'Open'; the search box top right; menus File and Help; toolbar with"
        " the Library (list icon) and Settings (gear) buttons; status bar 'Ready'.",
        [
            (1, "New project", "Neues Projekt"),
            (2, "Open project (a project file)", "Projekt öffnen (eine Projektdatei)"),
            (3, "Recent projects", "Letzte Projekte"),
        ],
    ),
    _pic(
        2, "new_project", "2",
        "New project",
        "Neues Projekt",
        "The 'New project' form, filled in with the example's details: Project name 'Beispiel – "
        "25 Sonden (Garching)' (required, red *), Project number TEST-001, Customer Testkunde "
        "GmbH, Address Garching b. München; Project location: Latitude 48.262, Longitude 11.668 "
        "(required), the button 'Choose on map…' and an (i) icon; Project description (optional,"
        " empty); Cancel / Create project.",
        [
            (1, "Project name (required)", "Projektname (Pflichtfeld)"),
            (2,
             "Latitude and longitude (WGS 84, decimal degrees)",
             "Breiten- und Längengrad (WGS 84, Dezimalgrad)"),
            (3, "Choose on map…", "Auf der Karte wählen…"),
        ],
    ),
    _pic(
        3, "project_overview", "3",
        "Project overview",
        "Projektübersicht",
        "The project overview of the example: header with 'Start page', the project name, the "
        "badge 'Active' and the buttons Project details / Save project / Scenarios; left 'BHE "
        "systems' with three cards: BHE system 1 (green; Active and Optimization ticked), BHE "
        "system 2 (yellow; Active and Simulation ticked), BHE system 3 (grey; not active, its "
        "ticks greyed); middle the map (OpenStreetMap) with the areas and boreholes of systems 1"
        " and 2 and the project pin; right 'Simulation period' with start and end year 0 / 10 "
        "for systems 1 and 2; footer cards Summary ('Notes to check', amber), Calculation "
        "('Start joint optimization'), Results and Report (greyed: no results yet); status bar "
        "with the project name and C:\\Projekte\\Beispielprojekt.optigeos.",
        [
            (1, "BHE systems (one card per system)", "EWS-Anlagen (eine Karte je Anlage)"),
            (2, "Active, Simulation, Optimization", "Aktiv, Simulation, Optimierung"),
            (3,
             "Map (the pin button shows all systems)",
             "Karte (die Stecknadel zeigt alle Anlagen)"),
            (4,
             "Simulation period: start and end year per system",
             "Simulationsdauer: Start- und Endjahr je Anlage"),
            (5, "Summary (check the inputs)", "Zusammenfassung (Eingaben prüfen)"),
            (6, "Calculation (start)", "Berechnung (starten)"),
            (7, "Results", "Ergebnisse"),
            (8, "Report", "Bericht"),
        ],
    ),
    _pic(
        4, "system_menu", "3",
        "Menu of a BHE system",
        "Menü einer EWS-Anlage",
        "Crop of the 'BHE systems' column with the menu of BHE system 1 open (the '⋯' button "
        "next to the colour and Edit buttons): 'Rename…'.",
        [
            (1, "The '⋯' button of the card", "Die Schaltfläche „⋯“ der Karte"),
            (2,
             "Rename… (also a double-click on the name)",
             "Umbenennen… (auch Doppelklick auf den Namen)"),
        ],
    ),
    _pic(
        5, "not_saved_badge", "3",
        "'Not saved' in the header",
        "„Nicht gespeichert“ in der Kopfzeile",
        "Crop of the project header after a change: the amber "
        "badge 'Not saved' next to 'Active', and the 'Save project' button with an amber mark.",
        [
            (1, "Not saved", "Nicht gespeichert"),
            (2, "Save project (Ctrl+S)", "Projekt speichern (Strg+S)"),
        ],
    ),
    _pic(
        6, "system_configuration", "4",
        "System configuration",
        "Anlagenkonfiguration",
        "System configuration of BHE system 1: left column Property (Import area polygon, "
        "Draw/Edit area, the menu button 'Drilling area (optional)'; no drilling area), "
        "Borehole field (Import BHE layout, BHE layout templates, Edit BHE "
        "layout, Set pilot boreholes, Initial layout for optimization; the line '25 BHEs (random"
        " start + CVT), BHE distance 5 m, β = 0.24 1/m'), Borehole depth 120 m, BHE distance 5 "
        "m, Property distance blank (2.5 m), Sensor locations (cut at the bottom: the column "
        "scrolls); middle the map (OpenStreetMap) with the property (green area), the 25 BHEs "
        "(red) along its south edge, the groundwater arrow and the cells of the initial layout, "
        "and the layer box 'Background map: OpenStreetMap' with 'Regions'; right the BHE table "
        "(Name, X [m], Y [m]) and 'Table'; Cancel / Save.",
        [
            (1,
             "Property, borehole field, depth and distances",
             "Grundstück, Sondenfeld, Tiefe und Abstände"),
            (2, "Background map and own map layers", "Hintergrundkarte und eigene Kartenebenen"),
            (3,
             "BHE table (X / Y from the project location)",
             "EWS-Tabelle (X / Y ab dem Projektstandort)"),
            (4, "BHE distance d_min", "Sondenabstand d_min"),
        ],
    ),
    _pic(
        7, "layout_editor", "4",
        "Editing the BHE layout",
        "EWS-Layout bearbeiten",
        "System configuration after 'Edit BHE layout': the map zoomed to the BHEs, the metric "
        "grid over the background map, the tool menu top left (Select / move, Add BHE, Delete "
        "BHE, Finish editing) and the hint 'Drag a BHE to move it. Click a BHE to select it.' at"
        " the bottom; the left column is locked while the editor is open.",
        [
            (1, "Tool menu of the editor", "Werkzeugmenü des Editors"),
        ],
    ),
    _pic(
        8, "layout_overlap", "4",
        "BHEs too close and overlapping",
        "Zu nahe und überlappende EWS",
        "System configuration with two problems made in the copy: BHE-2 0.1 m from BHE-1 "
        "(overlapping: closer than the borehole diameter) and BHE-3 4 m from BHE-1 (closer than "
        "d_min = 5 m). The map is zoomed to them (red rings, a red dashed line), the table rows "
        "1–3 are marked red / pink, the left column says '2 BHEs overlap: move or delete one' "
        "and '3 BHE pair(s) closer than 5 m (smallest distance 0.10 m)'. The copy has no initial"
        " layout ('No initial layout yet. The system design needs one…').",
        [
            (1, "Marked rows of the table", "Markierte Zeilen der Tabelle"),
            (2,
             "The lines on overlapping and close BHEs",
             "Die Zeilen zu überlappenden und zu nahen EWS"),
            (3, "The pair on the map", "Das Paar auf der Karte"),
        ],
    ),
    _pic(
        9, "layout_templates", "4",
        "Layout templates: maximum in area",
        "Layout-Vorlagen: Maximum in Fläche",
        "System configuration after 'BHE layout templates' with 'Maximum in area' chosen and "
        "calculated: the template panel (Single, Line, Rectangle, Open rectangle, L-shape, "
        "U-shape, Staggered, Circle, Maximum in area; 'Keep pilot boreholes'; 'BHE distance 5 m,"
        " property distance 2.5 m (half the BHE distance)'; Calculate; Finish editing) and the "
        "result on the map: '921 BHEs with at least 5 m distance, at least 2.5 m from the "
        "property boundary'.",
        [
            (1, "Template panel", "Vorlagenfeld"),
            (2, "Maximum in area", "Maximum in der Fläche"),
        ],
    ),
    _pic(
        11, "subsurface_page", "5",
        "Subsurface",
        "Untergrund",
        "The whole Subsurface page of BHE system 1 (taller than the window: grabbed as a whole, "
        "without menu and status bar): Library (materials, + Material, Import, Edit…, Delete); "
        "Geological profile with three layers (0–30 m Ton/Schluff, wassergesättigt; 30–70 m "
        "Sandstein; 70–120 m Granit), the Aquifer column (all three layers filled = water-"
        "bearing), the measured T-log (red) and the temperature the "
        "calculation uses (blue dashed), '+ Layer' and 'Layer table'; right: T-Log (Table, "
        "Import, '25 points (tlog.csv) 8.9 … 14.1 °C'), Groundwater (Include groundwater flow "
        "ticked, v 1e-7 m/s, k_f / i / Darcy q optional, flow direction 0° (azimuth) with "
        "compass N), Ground temperature (Reference depth (optimization), T0 "
        "10.5 °C, qGEO 0.065 W/m², gradient per layer, "
        "effective values λ = 2.61 W/mK, α = 1.077·10⁻⁶ m²/s); the note on shared values; Cancel"
        " / Save.",
        [
            (1, "Library of materials", "Materialbibliothek"),
            (2, "Geological profile", "Geologisches Profil"),
            (3, "Layer table", "Schichttabelle"),
            (4, "T-log", "T-Log"),
            (5, "Groundwater flow", "Grundwasserströmung"),
            (6, "Ground temperature (heat flux)", "Untergrundtemperatur (Wärmestrom)"),
        ],
    ),
    _pic(
        12, "profile_menu", "5",
        "Right-click menu of the profile",
        "Kontextmenü des Profils",
        "Crop of the geological profile with the right-click menu on layer 2 (Sandstein) at 50 "
        "m: 'Split layer here (at 50 m)', 'Delete layer 2 (Sandstein)', 'Add layer below (+10 "
        "m)', 'Unmark as aquifer', 'Assign material ▸'.",
    ),
    _pic(
        13, "ground_temperature", "5",
        "Ground temperature: T0 and heat flux",
        "Bodentemperatur: T0 und Wärmestrom",
        "Crop of the block 'Ground temperature' of the Subsurface page: Reference depth "
        "(optimization) blank, T0 10.5 °C, qGEO 0.065 W/m², 'Gradient per layer (qGEO/λ): 3.8 / "
        "2.8 / 1.9 K/100 m'.",
        [
            (1, "T0", "T0"),
            (2, "Heat flux qGEO", "Wärmestrom qGEO"),
        ],
    ),
    _pic(
        14, "groundwater", "5",
        "Groundwater",
        "Grundwasser",
        "Crop of the block 'Groundwater' after typing k_f = 5e-3 m/s and i = 0.003: Darcy q = "
        "1.5e-05 m/s and v = 2.59e-05 m/s are filled in (v yellow: high), the amber note on the "
        "high velocity (Péclet number at the borehole about 0.91; flow over the whole borehole "
        "length; a numerical model is recommended), the lines 'q = k_f · i = …' and 'v = 1.73 · "
        "q (ρc of water 4.18, of the ground 2.42 MJ/(m³·K))', flow direction 0° (azimuth) with "
        "the compass N; no aquifer note (every layer of the example is marked as aquifer).",
        [
            (1, "v: the velocity the calculation uses", "v: die Geschwindigkeit der Berechnung"),
            (2, "k_f and i (optional, fill in q and v)", "k_f und i (optional, ergeben q und v)"),
            (3, "Flow direction as azimuth (0° = north)", "Fließrichtung als Azimut (0° = Nord)"),
            (4,
             "The conversion q = k_f · i → v",
             "Die Umrechnung q = k_f · i → v"),
        ],
    ),
    _pic(
        15, "bhe_empty_field", "6",
        "BHE window with an empty field",
        "Erdwärmesonde mit einem leeren Feld",
        "Crop of the card 'Grout' of the BHE page of system 1 after clearing 'Heat capacity': "
        "the field red, under it 'Grout heat capacity is empty. Please enter a value (template "
        "value: c · ρ = 3.9 MJ/(m³·K)).'; Material 'Please select …', Thermal conductivity 2.0 "
        "W/(m·K), Density 1500 kg/m³.",
        [
            (1,
             "Empty field: marked red, blocks the calculation",
             "Leeres Feld: rot markiert, blockiert die Berechnung"),
        ],
    ),
    _pic(
        16, "demand_window", "7",
        "Heating / cooling demand",
        "Heiz- / Kühlbedarf",
        "The demand window of system 1 after the template of picture 17 (residential building, "
        "120 MWh/a, heating peaks 60 kW) and 'Add domestic hot water' (15 MWh/a): left 'Load "
        "data' ('Template: Residential building', monthly values, 1 year used for every "
        "operating year) and 'Conversion to ground load' (COP 4.5, cooling 'No cooling', …); "
        "right Show Building load / Ground load / Both (Both chosen), Resolution Monthly, Period"
        " One year, Table (on), Export; the chart with building heating + hot water (red area), "
        "ground extraction (red dashed) and the monthly peaks (red triangles); the monthly table"
        " (MWh) with energy, peak incl. hot water, duration, position and base load for heating "
        "and cooling. At this window size the app cuts the chart's y-axis title and one column "
        "title.",
    ),
    _pic(
        17, "demand_template", "7",
        "Load template with monthly distribution",
        "Lastvorlage mit Monatsverteilung",
        "The window 'From template' (button 'From template' of the demand window): the totals "
        "are 'Building load (heating / cooling demand)'; Load curve 'Residential building'; "
        "Building heating demand 120 MWh/a; Building cooling demand 0; Heating peak of the "
        "building, without hot water 60 kW; Cooling peak empty; Duration 6 h; right 'Monthly "
        "distribution [%]' (heating 21.0 / 18.0 / 16.0 / 0 … / 20.0 / 25.0 %, cooling shares) "
        "with 'Scale to 100 %' and 'Save as load template…'; Cancel / Apply. (Shown at its size "
        "hint, taller than its default 740 px: at 740 px the app cuts the hint texts.)",
        [
            (1,
             "What the totals are: building or ground load",
             "Art der Summen: Gebäude- oder Erdlast"),
            (2, "Load curve", "Lastkurve"),
            (3, "Annual totals", "Jahressummen"),
            (4, "Monthly distribution (editable)", "Monatsverteilung (änderbar)"),
        ],
    ),
    _pic(
        18, "demand_conversion", "7",
        "Conversion to ground load",
        "Umrechnung in Erdlast",
        "The card 'Conversion to ground load' of the same demand (the card alone): Heating: COP "
        "(SCOP) 4.5 and 'Monthly…'; Cooling: 'No cooling' (chosen), Free cooling (passive), "
        "Chiller / reversible heat pump, Both with free-cooling share 50 %, EER 5.2, Max. "
        "temperature for free cooling; 'Add domestic hot water' ticked with Annual total 15 "
        "MWh/a and COP hot water 3.2; 'Heating peaks include hot water (heat-pump capacity, as "
        "in EED)' ticked; the explanation line; 'Ground, year 1: extraction 103.6 · injection "
        "0.0 MWh/a'.",
        [
            (1, "No cooling", "Keine Kühlung"),
            (2, "Add domestic hot water", "Warmwasser hinzufügen"),
            (3, "Heating peaks include hot water", "Heizspitzen enthalten Warmwasser"),
        ],
    ),
    _pic(
        19, "simulation_parameters", "8",
        "Simulation parameters",
        "Simulationsparameter",
        "The whole page Simulation parameters of BHE system 2 (without menu and status bar): "
        "Numerical settings (Simulation duration 10 years, Time step 1 h, Computation model "
        "Coupled 1D (recommended)); Fluid temperature limits ('Limits apply to: BHE inlet (heat "
        "pump outlet)', Min. / Max. fluid temperature at the BHE inlet 0 / 38 °C entered); Soil "
        "temperature limit "
        "(check at the property boundary unticked, max. change 5 K default); Ground temperature "
        "field (ticked, mesh 12 m, buffer 30 m); Cancel / Save.",
        [
            (1, "Limits apply to", "Grenzwerte gelten für"),
        ],
    ),
    _pic(
        20, "optimization_settings", "9",
        "Optimization parameters",
        "Optimierungsparameter",
        "The whole page Optimization parameters of BHE system 1 (without menu and status bar): "
        "Optimization goal (Length (depth only); System design (position + depth) chosen; Max. "
        "coverage and Cost not available yet); Constraints (Min. depth 50 m, Max. depth 150 m, "
        "round up to whole metres ticked, Limits apply to BHE inlet (heat pump outlet), Min. / "
        "Max. fluid temperature at the BHE inlet -3 / 40 °C, limit the soil "
        "temperature change at the property boundary ticked with 2 K, Depth of the soil "
        "constraint 'Worst depth…'); Numerical settings (Simulation duration 10 years, Max. "
        "iterations 20, convergence thresholds 0.5 m / 0.1 m (defaults), Time step 1 h, Coupled "
        "1D); Ground temperature map (final layout) ticked, mesh 12 m, buffer 30 m.",
    ),
    _pic(
        21, "summary_blocking", "10",
        "Summary with an input that blocks",
        "Zusammenfassung mit einer blockierenden Eingabe",
        "The Summary window (made with the grout heat capacity of system 1 cleared in the copy),"
        " scrolled to '2. BHE' of BHE system 1: the rows Borehole type … Fluid freezing point, "
        "the row 'Grout heat capacity / density' with the red message 'Grout heat capacity is "
        "empty. Please enter a value (template value: c · ρ = 3.9 MJ/(m³·K)).'; the badges ('1 "
        "note', 'OK') and 'Open' buttons of the sections; Close / Export.",
        [
            (1,
             "The input that blocks the calculation",
             "Die Eingabe, die die Berechnung blockiert"),
        ],
    ),
    _pic(
        22, "blocked_start", "10",
        "The calculation cannot start yet",
        "Die Berechnung kann noch nicht starten",
        "The box after a click on Calculation while an input blocks: 'The calculation cannot "
        "start yet. Please correct these inputs:' • BHE system 1 – BHE: Grout heat capacity / "
        "density: Grout heat capacity is empty. Please enter a value (template value: c · ρ = "
        "3.9 MJ/(m³·K)).; buttons Open summary / Close.",
    ),
    _pic(
        23, "optimization_running", "11",
        "Optimization in progress",
        "Optimierung läuft",
        "The page 'Run optimization' of BHE system 1 while a length optimization runs (iteration"
        " 2): left 'Optimization is running…' and the Optimization configuration (Goal Length "
        "(depth only), 25 boreholes, duration 10 years, own operating years 1–10, max. "
        "iterations 20, thresholds, depths 50–150 m, T_min / T_max -3 / 40 °C, d_min 5 m, "
        "property distance 2.5 m, ΔT_max 2 K); middle 'Borehole layout (live)' (L = 100.0 m) and"
        " 'Optimization progress' (borehole length, min. and max. fluid temperature at the BHE "
        "inlet, soil ΔT at the property boundary, each with its limit); right the BHE table; "
        "Close.",
    ),
    _pic(
        24, "error_details", "11",
        "Error message with 'Show details'",
        "Fehlermeldung mit „Details einblenden“",
        "The error box of a run that cannot start (window title 'Simulation failed', not in the "
        "picture): 'The calculation cannot start because of these inputs: - Volume flow: must be"
        " greater than 0 (is -1 kg/s)'; buttons 'Show Details…' and Close. Made for the picture:"
        " the script set the flow of the run to -1 kg/s. The details (technical text) are not "
        "shown.",
    ),
    _pic(
        25, "simulation_results", "12",
        "Simulation results",
        "Simulationsergebnisse",
        "The page 'Simulation results' right after the simulation of BHE system 1 (alone, 10 "
        "years, hourly): Key figures (last calculation; Min. fluid temperature at the BHE inlet "
        "(heat pump outlet) 7.7 °C ✓ met, limit -3.0 °C, BHE outlet 9.6 °C; Max. 26.5 °C ✓ met, "
        "limit 40.0 °C, BHE outlet 22.4 °C; Max. ΔT in the ground temperature field 3.37 K; "
        "Extraction / injection 18.2 / 193.1 MWh/a; Peak extraction / injection 64.9 / 139.7 kW;"
        " Specific 46.6 W/m, 64 kWh/(m a); …); tabs Fluid temperature (chosen) and Ground "
        "temperature; Period 'Entire period' with from / to and the chart tools; the fluid "
        "temperature chart over 10 years with the lines T_max / T_min '(BHE inlet)'; right "
        "'Fluid temperature chart' (Mean fluid temperature, Borehole inlet (heat pump outlet), "
        "Borehole outlet (heat pump inlet)) and Scenarios ('No scenarios.'); Cancel / Save.",
        [
            (1, "Key figures (scroll for more)", "Kennwerte (weitere beim Blättern)"),
            (2, "Period of the chart", "Zeitraum des Diagramms"),
            (3, "Tab Ground temperature", "Registerkarte Untergrundtemperatur"),
        ],
    ),
    _pic(
        26, "ground_temperature_map", "12",
        "Ground temperature map (temperature)",
        "Karte der Untergrundtemperatur (Temperatur)",
        "Tab 'Ground temperature' of the Simulation results: the map 'Ground temperature [°C], "
        "section at z = 60 m' over a muted OpenStreetMap background ('Background map' ticked), "
        "with the available area (green outline), the BHEs (black dots) and the colour bar about "
        "12.4 … 15.9 °C (ticks 12.4 … 15.6); controls Section depth z 60.0 m, Buffer 30 m, Mesh "
        "12.0 m, 'Recompute map'; "
        "the quantity 'Temperature [°C]'.",
        [
            (1, "Temperature or change ΔT", "Temperatur oder Änderung ΔT"),
        ],
    ),
    _pic(
        27, "optimization_results", "12",
        "Optimization results with 'Adopt into the project'",
        "Ergebnisse Optimierung mit „In das Projekt übernehmen“",
        "The page 'Optimization results' (Results card after the length optimization): Results "
        "of 'Current results'; tabs Borehole layout (the map with the 25 BHEs, chosen), Fluid "
        "temperature, Thermal model; right the summary card scrolled down: Peak extraction / "
        "injection 64.9 / 139.7 kW, Specific 41.7 W/m, 58 kWh/(m a), Fluid temperature at the "
        "BHE inlet (heat pump outlet) min. / max. 8.3 / 25.3 °C (BHE outlet 10.1 / 21.2 °C), ΔT "
        "at the property boundary 2.00 K, Rounded up +0.34 m, Length correction 135 → 134 m, "
        "'Re-optimize fully', 'Adopt into the project'; Export, Cancel / Save; status bar "
        "'Optimization finished – show'.",
        [
            (1, "Adopt into the project", "In das Projekt übernehmen"),
        ],
    ),
    _pic(
        28, "last_year_chart", "12",
        "Fluid temperature in the last simulation year",
        "Fluidtemperatur im letzten Simulationsjahr",
        "Crop of the tab 'Fluid temperature' with Period 'Last simulation year': the fluid "
        "temperatures of year 10 over the months 1–12 (x axis 'Month of year 10'), the legend "
        "(Current · Borehole outlet / Mean fluid temperature / Borehole inlet) and the lines "
        "T_max (BHE inlet) 40 °C and T_min (BHE inlet) -3 °C.",
    ),
    _pic(
        29, "permit_criteria", "12",
        "Permit criteria",
        "Genehmigungskriterien",
        "The permit button of the Simulation results after a click: 'Permit criteria: met' "
        "(green; in German on two lines 'Genehmigungskriterien:' / 'eingehalten'). It turns red "
        "'not met' when a limit is broken and grey 'no limits' without limits.",
    ),
    _pic(
        30, "report_window", "13",
        "Report window",
        "Berichtsfenster",
        "The report window ('Report preview'): left Document (Report / Short report), Report "
        "language (Deutsch / English), Recommended variant 'Current results', 'Report details…' "
        "('Draft · version 1.0 · 6 texts missing'), Chapters (a tree with tick boxes); middle "
        "the A4 preview of the printed PDF (100 %, Fit width; 16 pages in German, 17 in "
        "English); right Report options (Report format PDF / HTML / DOCX, Refresh preview, "
        "Generate report); Close.",
    ),
    _pic(
        31, "report_pages", "13",
        "First pages of the report",
        "Erste Seiten des Berichts",
        "The first two pages of the report the report window prints (rendered from its PDF, on a"
        " dark background): title 'Bericht zur geothermischen Dimensionierung' / 'Report on the "
        "geothermal design' with the placeholder [Firma] / [Company], the release table (Version"
        " 1.0, Draft), the project table, chapter 1 with the result block; page 2 with the "
        "system parameters, the site plan of the BHEs (Figure 1) and chapter 2 with placeholders"
        " '[Angaben ergänzen: …]' / '[To be completed: …]'; the running footer with 'Seite n von"
        " 16' / 'Page n of 17'.",
    ),
    _pic(
        32, "library_materials", "14",
        "Library: ground materials",
        "Bibliothek: Bodenmaterialien",
        "The Library window (toolbar button or File > Library…), category 'Ground materials': "
        "Name, Thermal conductivity [W/(m·K)], Volumetric heat capacity [MJ/(m³·K)], Source "
        "('Supplied with the program'); Add / Edit / Delete / Close. Shown 1040 px wide (default"
        " 860 px, where the app cuts the column titles).",
        [
            (1,
             "Category (materials, grouts, fluids, BHE types, load templates)",
             "Kategorie (Materialien, Verfüllungen, Fluide, Sondentypen, Lastvorlagen)"),
            (2, "Add an own entry", "Eigenen Eintrag hinzufügen"),
        ],
    ),
    _pic(
        33, "settings", "14",
        "Settings",
        "Einstellungen",
        "The Settings window (gear button): Language (English / Deutsch), Text size '100 % "
        "(default)'; Cancel / Save.",
        [
            (1, "Language", "Sprache"),
            (2, "Text size", "Textgröße"),
        ],
    ),
    _pic(
        34, "project_location", "2",
        "Project location on the map",
        "Projektstandort auf der Karte",
        "The window 'Project location' (button 'Choose on map…'): the search field with "
        "'Garching b. München' and 'Search'; the OpenStreetMap map of the Garching research "
        "campus with the blue pin at 48.262 / 11.668; Latitude 48.262000 / Longitude 11.668000; "
        "the line 'ETRS89 / UTM zone 32N (EPSG:25832): E 698002.9 m, N 5348862.3 m'; Cancel / "
        "Use this location.",
        [
            (1, "Search a place", "Ort suchen"),
            (2, "The pin (click or drag)", "Die Stecknadel (klicken oder ziehen)"),
            (3, "Use this location", "Standort übernehmen"),
        ],
    ),
    _pic(
        35, "rename_system", "3",
        "Rename a BHE system",
        "EWS-Anlage umbenennen",
        "The question 'Rename BHE system' (title not in the picture): 'Name of BHE system 1 "
        "(empty: “BHE system 1”, at most 40 characters):' with a typed name ('BHE field north' /"
        " 'Erdwärmesonden Nord'); OK / Cancel.",
    ),
    _pic(
        38, "help_menu", "1, 14",
        "Help menu",
        "Menü Hilfe",
        "The Help menu of the project window: 'User manual' (F1), 'User manual (PDF)', 'About "
        "OptiGeoS'.",
        [
            (1, "User manual (PDF)", "Benutzerhandbuch (PDF)"),
        ],
    ),
    _pic(
        39, "layer_table", "5",
        "Layer table",
        "Schichttabelle",
        "The pop-up 'Layer table' of the Subsurface page: columns Final depth (m), Material, λ "
        "[W/(m·K)], c_v [MJ/(m³·K)] with the rows 30 / Ton/Schluff, … / 1.7 / 2.5, 70 / "
        "Sandstein / 2.3 / 2.2, 120 / Granit / 3.4 / 2.55 and an empty row 4; the hint 'Ctrl+V "
        "pastes cells copied from a spreadsheet, Ctrl+C copies the selected rows; right-click "
        "for more. Save applies the changes and closes the table.'; buttons Open…, Insert row, "
        "Delete rows, Save, Close.",
    ),
    _pic(
        40, "bhe_new_window", "6",
        "BHE window of a new system",
        "Erdwärmesonde einer neuen Anlage",
        "The whole BHE page of a system without inputs (BHE system 3 ticked Active; the app "
        "window made taller so nothing scrolls): BHE type and geometry with five empty fields "
        "marked yellow 'Value is missing', the grout and heat-carrier fields red with their "
        "messages and template values (e.g. 'Volume flow is empty. Please enter a value "
        "(template value: 1.45 m³/h per borehole).'), the cross-section drawing (152 mm / 70 mm)"
        " and bottom left '13 fields need attention'.",
    ),
    _pic(
        41, "footer_blocked", "10",
        "Summary and Calculation cards with an input to fix",
        "Karten Zusammenfassung und Berechnung mit einer zu korrigierenden Eingabe",
        "Crop of the overview's footer while an input blocks: the card Summary red 'Inputs to "
        "fix', the card Calculation grey ('Start simulation'; it stays clickable and lists the "
        "inputs, picture 22), Results and Report greyed.",
        [
            (1, "Summary: inputs to fix", "Zusammenfassung: Eingaben korrigieren"),
            (2, "Calculation: lists the inputs", "Berechnung: nennt die Eingaben"),
        ],
    ),
    _pic(
        42, "bhe_distance_question", "11",
        "BHEs closer than d_min",
        "EWS näher als d_min",
        "The question 'BHE distance' at the start of a calculation (setting 'Ask before "
        "calculating'; made with BHE-2 moved 3 m from BHE-1): 'BHE system 1: 1 pair of boreholes"
        " is closer than the BHE distance d_min (5 m), 3.00 m apart. Calculate anyway?' with the"
        " explanation and the buttons Calculate / Cancel (default).",
    ),
    _pic(
        43, "adopt_question", "12",
        "Adopt the optimized design",
        "Optimiertes Design übernehmen",
        "The question 'Adopt into the project': 'Adopt the optimized design into the project?' •"
        " BHE system 1: borehole length 120 m → 134 m; the calculation choice becomes "
        "Simulation. 'Nothing is written to the project file until you save the project.' The "
        "tick box 'Save the current inputs and these results as a scenario first (to undo: load "
        "this scenario)' ticked; Adopt / Cancel.",
    ),
    _pic(
        44, "results_borehole_layout", "12",
        "Results and borehole layout",
        "Ergebnisse und Sondenanordnung",
        "The page of the Results card after the simulation, titled 'Results and borehole "
        "layout': Results of 'Current results'; tabs Borehole layout (the map with the 25 BHEs, "
        "chosen), Fluid temperature, Thermal model; right 'Borehole field configuration' (Number"
        " of boreholes 25 pcs., Borehole depth 120 m, Extraction / injection 18.2 / 193.1 MWh/a,"
        " Peak 64.9 / 139.7 kW, Specific 46.6 W/m, 64 kWh/(m a), Fluid temperature at the BHE "
        "inlet (heat pump outlet) min. / max. 7.7 / 26.5 °C, BHE outlet 9.6 / 22.4 °C, soil "
        "values averaged down to 120 m, the laminar-flow note); Export, Cancel / Save.",
    ),
    _pic(
        45, "library_templates", "14",
        "Library: load templates",
        "Bibliothek: Lastvorlagen",
        "The Library window, category 'Load templates': Residential building, Office building, "
        "School with their twelve monthly heating and cooling shares; Source 'Supplied with the "
        "program'.",
    ),
    _pic(
        46, "system_page", "3",
        "Page of a BHE system",
        "Seite einer EWS-Anlage",
        "The page of BHE system 1 (Edit on its card): title 'BHE system 1' with its colour; the "
        "cards Subsurface ('Shared by all BHE systems (last edited in BHE system 1)'), BHE, "
        "System configuration, Heating / cooling demand, Heat pump (greyed: 'Heat pump not "
        "available yet'), Simulation parameters (greyed: 'Not used by the optimization – see "
        "Optimization parameters', system 1 has Optimization ticked), Image documentation, "
        "Optimization parameters, Sensitivity analysis (greyed); Back and Project details.",
        [
            (1, "Subsurface", "Untergrund"),
            (2, "BHE", "EWS"),
            (3, "System configuration", "Anlagenkonfiguration"),
            (4, "Heating / cooling demand", "Wärme-/Kältebedarf"),
            (5, "Optimization parameters", "Optimierungsparameter"),
        ],
    ),
    _pic(
        47, "key_figures", "12",
        "Key figures",
        "Kennwerte",
        "The column 'Key figures' of the Simulation results as a whole (it scrolls on its own): "
        "the values of picture 25, then 'Soil values averaged over the borehole length: 120 m', "
        "the amber note on laminar flow (Re = 2126 per pipe at 0.350 kg/s per borehole; "
        "turbulent from about 2300; Rb = 0.089 m·K/W), 'Notes (9)' and the permit button "
        "'Permit criteria: met' (green, after a click).",
        [
            (1, "Permit criteria", "Genehmigungskriterien"),
        ],
    ),
    _pic(
        48, "ground_temperature_change", "12",
        "Ground temperature map (change ΔT)",
        "Karte der Untergrundtemperatur (Änderung ΔT)",
        "The map of picture 26 with the quantity 'Change ΔT [K]': 'Ground temperature change ΔT "
        "[K], section at z = 60 m', colour bar about 0.0 … 3.4 K (ticks 0.0 … 3.2).",
        [
            (1, "Temperature or change ΔT", "Temperatur oder Änderung ΔT"),
        ],
    ),
    _pic(
        49, "optimization_finished", "11",
        "Optimization finished",
        "Optimierung abgeschlossen",
        "The page of picture 23 after the run: 'Optimization converged', 'BHE system 1: 134 m, "
        "25 boreholes (corrected from 135 m)', 'Details and notes (15)'; 'Optimal layout' L = "
        "134.0 m; the progress charts with the grey band 'Final check'; 'Export layout "
        "(GeoJSON)' enabled.",
    ),
]
PICTURES.extend(_PICTURE_TABLE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
