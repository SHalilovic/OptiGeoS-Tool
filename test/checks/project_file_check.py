# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the project files and app basics of batch P1 (ROB-20, ROB-21, B-10,
V-07, PE-15; about 10 s).

    python -B test/checks/project_file_check.py

1. Damaged and foreign files (``gui.core.project.load_project``): 14 files built as in the
   analysis repros (empty, truncated, binary, Latin-1, ``[]``, ``42``, GeoJSON, a
   settings-like JSON, ``arrays`` as text, a system as text, ``meta`` null, ``versions``
   as a dict, version "9.9", UTF-8 with a byte order mark), plus a missing file, a
   folder and a configuration as text: each raises ``ProjectFileError`` of the expected
   kind (the damaged part named) and its ``message()`` holds no Python error text; the BOM
   file loads like the plain one; version 9.9 loads and ``version_note()`` names it; a
   ``table_data`` that is text is removed with a log line and the project loads.
2. Every stage project and ``test/Beispielprojekt.optigeos`` passes ``check_structure``
   unchanged.
3. Saving: a ``set()`` in ``meta`` raises ``TypeError``, the file stays byte for byte and no
   ``.saving`` file is left; a read-only file raises ``PermissionError``, stays unchanged
   (``describe_save_error``: "no_access", offer Save As); a missing folder raises
   ``FileNotFoundError`` and the path is not added to the recent list; a normal save writes
   JSON equal to the project (its file paths relative) and leaves no ``.saving`` file.
4. Helpers: ``safe_file_name('A/B: C') == 'A_B_ C'``; ``default_project_folder`` is never
   the program folder.
5. B-10: after an emulated dark palette ``force_light_palette`` gives a Base lightness
   > 200 and a link colour with a contrast of at least 4.5 on white; the manual's links
   are brand green and underlined, also under the dark palette.
6. V-07 / PE-15: ``window_chrome.app_icon()`` is not null and has the sizes 16 … 256 px; on
   Windows ``main.set_app_user_model_id`` sets the process' ID; the project chrome of a
   stub window hides its Library and Settings toolbar buttons while locked and shows them
   again (their menu entries disabled meanwhile).

Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
import glob
import json
import logging
import os
import shutil
import stat
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="optigeos_project_file_check_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ[_key] = os.path.join(TMP, _sub)
    os.makedirs(os.environ[_key], exist_ok=True)
WORK = os.path.join(TMP, "work")
os.makedirs(WORK, exist_ok=True)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

FAILED = []
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
# words that only Python's error texts use: never in a message for the user
PYTHON_TEXT = (
    "Traceback",
    "Error",
    "Exception",
    "Expecting",
    "codec",
    "decode",
    "attribute",
    "Errno",
    "column",
    "char ",
    "NoneType",
    "'list'",
    "'str'",
    "'int'",
    "'dict'",
    "<class",
)


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


class _Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def _write(name, data):
    path = os.path.join(WORK, name)
    with open(path, "wb") as handle:
        handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def _dumps(data):
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------------------
# 1 damaged and foreign files
# ---------------------------------------------------------------------------
def broken_files():
    from gui.core import project as project_mod

    print("\n1 damaged and foreign files")
    good = open(EXAMPLE, encoding="utf-8").read()
    example = json.loads(good)
    png = open(os.path.join(ROOT, "gui", "resources", "images", "logo_mark.png"), "rb").read()
    newer = dict(example, version="9.9")
    config_text = copy.deepcopy(example)
    config_text["arrays"]["1"]["config"] = "abc"
    # (name, bytes, expected kind or None = loads, damaged part, GeoJSON)
    cases = [
        ("empty", b"", "unreadable", (), False),
        ("truncated", good[: len(good) // 2].encode("utf-8"), "unreadable", (), False),
        ("binary", png, "unreadable", (), False),
        ("latin1", good.encode("latin-1", errors="replace"), "unreadable", (), False),
        ("json_list", b"[]", "not_project", (), False),
        ("json_number", b"42", "not_project", (), False),
        ("geojson", _dumps({"type": "FeatureCollection", "features": []}), "not_project", (), True),
        ("settings_like", _dumps({"recent_projects": [], "language": "de"}), "not_project", (), False),
        ("arrays_text", _dumps({"version": "1.0", "meta": {"name": "x"}, "arrays": "abc"}), "damaged", ("arrays",), False),
        ("plant_text", _dumps({"version": "1.0", "meta": {"name": "x"}, "arrays": {"1": "abc"}}), "damaged", ("arrays", "1"), False),
        ("meta_null", _dumps({"meta": None, "arrays": {"1": {}}}), "damaged", ("meta",), False),
        ("versions_dict", _dumps({"meta": {"name": "x"}, "arrays": {}, "versions": {"a": 1}}), "damaged", ("versions",), False),
        ("version_9_9", _dumps(newer), None, (), False),
        ("utf8_bom", b"\xef\xbb\xbf" + good.encode("utf-8"), None, (), False),
        # three more: a configuration as text, a missing file, a folder
        ("config_text", _dumps(config_text), "damaged", ("arrays", "1", "config"), False),
    ]
    check(good.encode("latin-1", errors="replace") != good.encode("utf-8"), "the example holds characters that Latin-1 writes differently")
    loaded = {}
    for name, data, kind, part, geojson in cases:
        path = _write(f"{name}{project_mod.PROJECT_EXT}", data)
        try:
            loaded[name] = project_mod.load_project(path)
            got = None
        except project_mod.ProjectFileError as exc:
            got = exc
        except Exception as exc:  # pylint: disable=broad-except
            check(False, f"1 {name}: {type(exc).__name__} instead of ProjectFileError ({exc})")
            continue
        if kind is None:
            check(got is None, f"1 {name}: loads" + ("" if got is None else f" (got {got.kind}: {got.technical()})"))
            continue
        if got is None:
            check(False, f"1 {name}: loaded, expected {kind}")
            continue
        text = got.message()
        python = [word for word in PYTHON_TEXT if word in text]
        check(
            got.kind == kind and (not part or got.part == part) and got.geojson == geojson,
            f"1 {name}: {got.kind}{' ' + '.'.join(got.part) if got.part else ''}"
            f"{' (GeoJSON)' if got.geojson else ''} (expected {kind})",
        )
        check(not python and os.path.normpath(path) in text and str(got) == text, f"1 {name}: plain message: {text}")
    for name, path, kind in (
        ("missing file", os.path.join(WORK, "no_such_file.optigeos"), "not_found"),
        ("a folder", os.path.join(WORK, "folder.optigeos"), "no_access" if sys.platform == "win32" else "unreadable"),
    ):
        if name == "a folder":
            os.makedirs(path, exist_ok=True)
        try:
            project_mod.load_project(path)
            check(False, f"1 {name}: loaded, expected {kind}")
        except project_mod.ProjectFileError as exc:
            text = exc.message()
            check(exc.kind == kind and not [w for w in PYTHON_TEXT if w in text], f"1 {name}: {exc.kind}: {text}")
    plain = project_mod.load_project(_write("plain.optigeos", good))
    check("utf8_bom" in loaded and loaded["utf8_bom"] == plain, "1 the BOM file loads like the plain file")
    note = project_mod.version_note(loaded.get("version_9_9"), os.path.join(WORK, "version_9_9.optigeos"))
    check(note is not None and "9.9" in note and project_mod.PROJECT_VERSION in note, f"1 version 9.9 loads with a note: {note}")
    check(project_mod.version_note(plain) is None, "1 a current project has no version note")

    # an optional part of the wrong type: removed with a log line, the project loads
    records = _Records()
    logging.getLogger("gui.core.project").addHandler(records)
    repaired = copy.deepcopy(example)
    repaired["arrays"]["1"]["config"]["table_data"] = "abc"
    repaired["timeline"] = "abc"
    try:
        project = project_mod.load_project(_write("table_text.optigeos", _dumps(repaired)))
        config = project["arrays"]["1"]["config"]
        # (the timeline is written in again by the migration of this version-0.1 project)
        check(
            "table_data" not in config and isinstance(project.get("timeline"), dict),
            "1 table_data / timeline as text: removed, the project loads",
        )
        check(any("table_data" in line for line in records.lines), f"1 ... with a log line ({len(records.lines)} lines)")
    except project_mod.ProjectFileError as exc:
        check(False, f"1 table_data as text: {exc.technical()}")
    finally:
        logging.getLogger("gui.core.project").removeHandler(records)


# ---------------------------------------------------------------------------
# 2 stage projects
# ---------------------------------------------------------------------------
def stage_projects():
    from gui.core import project as project_mod

    print("\n2 stage projects")
    files = sorted(glob.glob(os.path.join(ROOT, "test", "stage_checks", "*.optigeos"))) + [EXAMPLE]
    passed = 0
    for path in files:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        before = copy.deepcopy(data)
        try:
            repaired = project_mod.check_structure(data, path)
        except project_mod.ProjectFileError as exc:
            check(False, f"2 {os.path.basename(path)}: {exc.technical()}")
            continue
        if repaired == [] and data == before:
            passed += 1
        else:
            check(False, f"2 {os.path.basename(path)}: changed ({repaired})")
    check(passed == len(files) == 12, f"2 {passed} of {len(files)} projects pass check_structure unchanged")


# ---------------------------------------------------------------------------
# 3 saving
# ---------------------------------------------------------------------------
def _bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def saving():
    from gui.core import project as project_mod
    from gui.core import settings

    print("\n3 saving")
    path = os.path.join(WORK, "save_bad.optigeos")
    shutil.copyfile(EXAMPLE, path)
    before = _bytes(path)
    project = project_mod.load_project(path)
    project["meta"]["bad"] = {1, 2}
    try:
        project_mod.save_project(path, project)
        check(False, "3 a set() in meta: saved?")
    except TypeError as exc:
        kind, text, offer = project_mod.describe_save_error(exc, path)
        check(kind == "bad_value" and not offer, f"3 a set() in meta: TypeError, {kind}: {text}")
    check(_bytes(path) == before, f"3 ... the file is byte for byte as before ({len(before)} B)")
    check(not os.path.exists(path + project_mod.SAVING_SUFFIX), "3 ... no .saving file is left")
    project["meta"].pop("bad")

    readonly = os.path.join(WORK, "save_readonly.optigeos")
    shutil.copyfile(EXAMPLE, readonly)
    before = _bytes(readonly)
    os.chmod(readonly, stat.S_IREAD)
    try:
        project_mod.save_project(readonly, copy.deepcopy(project))
        check(False, "3 a read-only file: saved?")
    except PermissionError as exc:
        kind, text, offer = project_mod.describe_save_error(exc, readonly)
        check(kind == "no_access" and offer and os.path.normpath(readonly) in text, f"3 a read-only file: PermissionError, {kind}, offer Save As: {text}")
    except Exception as exc:  # pylint: disable=broad-except
        check(False, f"3 a read-only file: {type(exc).__name__}: {exc}")
    finally:
        os.chmod(readonly, stat.S_IWRITE | stat.S_IREAD)
    check(_bytes(readonly) == before, "3 ... the file is unchanged")
    check(not os.path.exists(readonly + project_mod.SAVING_SUFFIX), "3 ... no .saving file is left")

    missing = os.path.join(WORK, "no", "such", "folder", "x.optigeos")
    try:
        project_mod.save_project(missing, copy.deepcopy(project))
        check(False, "3 a missing folder: saved?")
    except FileNotFoundError as exc:
        kind, text, offer = project_mod.describe_save_error(exc, missing)
        check(kind == "no_folder" and offer, f"3 a missing folder: FileNotFoundError, {kind}: {text}")
    recent = [os.path.normcase(p) for p in settings.get("recent_projects", [])]
    check(os.path.normcase(os.path.abspath(missing)) not in recent, "3 ... not added to the recent projects")

    target = os.path.join(WORK, "saved_ok.optigeos")
    written = project_mod.save_project(target, project)
    with open(written, encoding="utf-8") as handle:
        stored = json.load(handle)
    expected = json.loads(json.dumps(project))
    folder = os.path.dirname(os.path.abspath(written))
    for container, key in list(project_mod.path_slots(expected)):
        container[key] = project_mod.relative_path(container[key], folder)
    check(stored == expected, "3 a normal save writes JSON equal to the project")
    check(not os.path.exists(written + project_mod.SAVING_SUFFIX), "3 ... no .saving file is left")
    recent = [os.path.normcase(p) for p in settings.get("recent_projects", [])]
    check(bool(recent) and recent[0] == os.path.normcase(os.path.abspath(written)), "3 ... and the file is first in the recent projects")


# ---------------------------------------------------------------------------
# 4 helpers
# ---------------------------------------------------------------------------
def helpers():
    from gui.core import paths
    from gui.core import project as project_mod

    print("\n4 helpers")
    name = project_mod.safe_file_name("A/B: C")
    check(name == "A_B_ C", f"4 safe_file_name('A/B: C') == 'A_B_ C' ({name!r})")
    check(project_mod.safe_file_name('a\\b*c?d"e<f>g|h') == "a_b_c_d_e_f_g_h", "4 every character Windows refuses becomes _")
    program = os.path.normcase(os.path.abspath(paths.project_root()))
    for current in (None, EXAMPLE, os.path.join(WORK, "x.optigeos")):
        folder = project_mod.default_project_folder(current)
        here = os.path.normcase(os.path.abspath(folder))
        check(
            os.path.isdir(folder) and here != program and not here.startswith(program + os.sep),
            f"4 default_project_folder({os.path.basename(current) if current else None}) = {folder}",
        )
    check(
        os.path.normcase(project_mod.default_project_folder(os.path.join(WORK, "x.optigeos"))) == os.path.normcase(WORK),
        "4 ... the folder of the project open",
    )


# ---------------------------------------------------------------------------
# 5 light palette and the manual's links
# ---------------------------------------------------------------------------
def _luminance(color):
    def channel(value):
        value /= 255.0
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(color.red()) + 0.7152 * channel(color.green()) + 0.0722 * channel(color.blue())


def _contrast_on_white(color):
    return 1.05 / (_luminance(color) + 0.05)


def _anchor_formats(document):
    formats = []
    block = document.firstBlock()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.isValid() and fragment.charFormat().isAnchor():
                formats.append(fragment.charFormat())
            it += 1
        block = block.next()
    return formats


def palette(app):
    from PySide6.QtGui import QColor, QPalette

    from gui.dialogs.manual_dialog import ManualDialog
    from gui.style import C, force_light_palette

    print("\n5 light palette")
    app.setStyle("Fusion")
    dark = QPalette()
    for role, value in (
        (QPalette.ColorRole.Window, "#202020"),
        (QPalette.ColorRole.WindowText, "#FFFFFF"),
        (QPalette.ColorRole.Base, "#1E1E1E"),
        (QPalette.ColorRole.Text, "#FFFFFF"),
        (QPalette.ColorRole.Button, "#2D2D2D"),
        (QPalette.ColorRole.ButtonText, "#FFFFFF"),
        (QPalette.ColorRole.Link, "#9CDCFE"),
    ):
        dark.setColor(role, QColor(value))
    app.setPalette(dark)
    base = app.palette().color(QPalette.ColorRole.Base)
    check(base.lightness() < 60, f"5 the emulated dark palette is set (Base lightness {base.lightness()})")

    dialog = ManualDialog(None, language="en")
    anchors = _anchor_formats(dialog.browser.document())
    brand = QColor(C["brand"]).name()
    right = [f for f in anchors if f.foreground().color().name() == brand and f.fontUnderline()]
    check(bool(anchors) and len(right) == len(anchors), f"5 under the dark palette the manual's {len(anchors)} links are {brand} and underlined ({len(right)})")
    check(_contrast_on_white(QColor(brand)) >= 4.5, f"5 ... contrast on white {_contrast_on_white(QColor(brand)):.1f} (>= 4.5)")
    dialog.deleteLater()

    force_light_palette(app)
    base = app.palette().color(QPalette.ColorRole.Base)
    link = app.palette().color(QPalette.ColorRole.Link)
    window = app.palette().color(QPalette.ColorRole.Window)
    check(base.lightness() > 200, f"5 force_light_palette: Base lightness {base.lightness()} (> 200)")
    check(window.lightness() > 200, f"5 ... Window lightness {window.lightness()} (> 200)")
    contrast = _contrast_on_white(link)
    check(contrast >= 4.5, f"5 ... link {link.name()} has a contrast of {contrast:.1f} on white (>= 4.5)")


# ---------------------------------------------------------------------------
# 6 app icon, app ID, toolbar while a page is shown
# ---------------------------------------------------------------------------
def chrome(app):
    import subprocess

    from PySide6.QtWidgets import QMainWindow, QToolButton

    from gui.widgets import window_chrome

    print("\n6 app icon, app ID, toolbar")
    icon = window_chrome.app_icon()
    sizes = sorted({size.width() for size in icon.availableSizes()})
    check(not icon.isNull(), "6 app_icon() is not null")
    check(set(window_chrome.APP_ICON_SIZES) <= set(sizes), f"6 ... drawn at {sizes} px")
    if sys.platform == "win32":
        # in a process of its own: importing main sets up the app log and the display scale
        script = chr(10).join(
            [
                "import sys; sys.path.insert(0, sys.argv[1]); sys.argv[1:] = []",
                "import ctypes",
                "from ctypes import wintypes",
                "import main",
                "print('set', main.set_app_user_model_id())",
                "value = wintypes.LPWSTR()",
                "ok = ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value)) == 0",
                "print('id', value.value if ok else None, main.APP_USER_MODEL_ID)",
                "if ok:",
                "    ctypes.windll.ole32.CoTaskMemFree(value)",
            ]
        )
        done = subprocess.run(
            [sys.executable, "-B", "-c", script, ROOT],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )
        lines = dict(line.split(" ", 1) for line in done.stdout.splitlines() if " " in line)
        got, wanted = (lines.get("id", "None None").split(" ") + [None])[:2]
        check(lines.get("set") == "True" and got == wanted == "TUM.OptiGeoS.BHEPlanningTool", f"6 main.set_app_user_model_id: the process' ID is {got!r} ({done.stderr.strip()[-200:]})")

    class Stub(QMainWindow):
        project = {"meta": {"name": "Stub"}}
        project_path = None

        def __getattr__(self, name):
            if name.startswith("_open") or name.startswith("_save") or name in ("open_library", "_start_calculation"):
                return lambda *args: None
            raise AttributeError(name)

    window = Stub()
    window_chrome.install_project_chrome(window)
    window.resize(900, 300)
    window.show()
    app.processEvents()
    items = getattr(window, "_chrome_toolbar_items", [])
    buttons = {b.objectName(): b for b in window.findChildren(QToolButton) if b.objectName()}
    check(len(items) == 2 and {"libraryMenuButton", "settingsMenuButton"} <= set(buttons), "6 the toolbar keeps its Library and Settings items")
    window_chrome.set_chrome_locked(window, True)
    app.processEvents()
    hidden = all(not item.isVisible() for item in items) and not buttons["libraryMenuButton"].isVisible() and not buttons["settingsMenuButton"].isVisible()
    disabled = all(not action.isEnabled() for action in window._chrome_lockable)
    check(hidden and disabled, "6 locked (a form page): both toolbar buttons hidden, the menu entries disabled")
    window_chrome.set_chrome_locked(window, False)
    app.processEvents()
    shown = all(item.isVisible() for item in items) and buttons["libraryMenuButton"].isVisible()
    enabled = all(action.isEnabled() for action in window._chrome_lockable)
    check(shown and enabled, "6 unlocked: both visible and enabled again")
    window.close()
    window.deleteLater()


def main():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from database import initialize
    from gui.core import settings

    initialize()
    settings.load()
    broken_files()
    stage_projects()
    saving()
    helpers()
    palette(app)
    chrome(app)
    app.processEvents()
    if FAILED:
        print(f"\n{len(FAILED)} check(s) failed.")
        return 1
    print("\nall checks passed.")
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        sys.stdout.flush()
        shutil.rmtree(TMP, ignore_errors=True)
        os._exit(code)
