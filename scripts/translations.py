# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS_FILES = [
    ROOT / "translations" / "app_en.ts",
    ROOT / "translations" / "app_de.ts",
]
EXTRACT = ROOT / "gui" / "core" / "_i18n_extract.py"
_HELPERS = {"_field_label", "_radio", "_section_title", "_card", "_option_section"}


def source_files() -> list[Path]:
    files: list[Path] = []
    for folder in ("dialogs", "windows", "widgets"):
        files.extend(sorted((ROOT / "gui" / folder).glob("*.py")))
    files.append(ROOT / "gui" / "core" / "timeline_validation.py")
    files.append(ROOT / "gui" / "core" / "project_summary.py")
    files.append(ROOT / "gui" / "core" / "report_builder.py")
    # shown names of the supplied load templates (context "LoadTemplates")
    files.append(ROOT / "gui" / "core" / "template_names.py")
    # chart tools of every chart (context "ChartToolbar")
    files.append(ROOT / "gui" / "core" / "chart_toolbar.py")
    # set-up messages and notes (_tr, context "GuiAdapter")
    files.append(ROOT / "gui" / "core" / "gui_adapter.py")
    # colour names of the systems (QT_TRANSLATE_NOOP, context "SystemColors")
    files.append(ROOT / "gui" / "core" / "system_colors.py")
    # plausibility labels and notes (context "Plausibility")
    files.append(ROOT / "gui" / "core" / "plausibility.py")
    # coordinate reference systems: names (QT_TRANSLATE_NOOP) and questions (context "Crs")
    files.append(ROOT / "gui" / "core" / "crs.py")
    # export of the borehole positions (context "PositionExport")
    files.append(ROOT / "gui" / "core" / "position_export.py")
    # export of the project summary (context "SummaryExport")
    files.append(ROOT / "gui" / "core" / "summary_export.py")
    # photos and plans of the systems (context "Photos")
    files.append(ROOT / "gui" / "core" / "photos.py")
    # monthly table: peak-load rules and texts (context "MonthlyTable")
    files.append(ROOT / "gui" / "core" / "monthly_table.py")
    # pipe distance definitions: names and texts (context "PipeSpacing")
    files.append(ROOT / "gui" / "core" / "pipe_spacing.py")
    # building to ground load conversion: names and notes (context "DemandModel")
    files.append(ROOT / "gui" / "core" / "demand_model.py")
    # import of load files: choices and problems (context "DemandImport")
    files.append(ROOT / "gui" / "core" / "demand_import.py")
    # export of the demand table and charts: column names (context "DemandExport")
    files.append(ROOT / "gui" / "core" / "demand_export.py")
    # report outline: chapter, figure and table labels (context "ReportOutline")
    files.append(ROOT / "gui" / "core" / "report_outline.py")
    # report documents: chart labels of the report figures (context "ReportBuilder")
    files.append(ROOT / "gui" / "core" / "report_document.py")
    # PDF printing of the report: error texts (context "ReportPrint")
    files.append(ROOT / "gui" / "core" / "report_print.py")
    # input checks of the forms: messages and window names (_tr / QT_TRANSLATE_NOOP,
    # context "InputRules")
    files.append(ROOT / "gui" / "core" / "input_rules.py")
    # groundwater flow direction: compass points and texts (context "FlowDirection")
    files.append(ROOT / "gui" / "core" / "flow_direction.py")
    # default names of the BHE systems (context "SystemNames")
    files.append(ROOT / "gui" / "core" / "system_names.py")
    # project files: window names and load / save messages (context "ProjectFile")
    files.append(ROOT / "gui" / "core" / "project.py")
    # number parsing and the load figures of the results page: no texts today, scanned so
    # that a text added later is not missed
    files.append(ROOT / "gui" / "core" / "numbers.py")
    files.append(ROOT / "gui" / "core" / "load_figures.py")
    # backend texts: ui_text("...") of backend/i18n.py, context "Backend" (also
    # backend/errors.py, backend/validation.py, backend/models/fluid_reference.py)
    files.extend(sorted((ROOT / "backend").rglob("*.py")))
    if EXTRACT.is_file():
        files.append(EXTRACT)
    return files


def _add(found: dict[str, set[str]], context: str, text: str) -> None:
    if context and text:
        found.setdefault(context, set()).add(text)


# module-level translate helpers: name -> fixed context (their first argument is the text)
_MODULE_TR = {
    "_t": "ProjectSummary",
    "_rb": "ReportBuilder",
    "_translate_report_text": "ReportBuilder",
    "ui_text": "Backend",
}


def _sink(call) -> tuple[int, str | None] | None:
    """``(argument index, fixed context or None)`` when ``call`` translates an argument.

    None as context: the context is the class the call is in (``bind`` uses the
    owner's class name, ``self.tr`` the class).
    """
    func = call.func
    if isinstance(func, ast.Name):
        if func.id == "bind":
            return 2, None
        # gui/widgets/form_card.py, gui/widgets/import_button.py: they bind() their text
        # argument to the owner
        if func.id in ("make_field_label", "make_form_card", "create_import_button"):
            return 1, None
        if func.id in _MODULE_TR:
            return 0, _MODULE_TR[func.id]
    if isinstance(func, ast.Attribute):
        if func.attr == "tr" and isinstance(func.value, ast.Name) and func.value.id == "self":
            return 0, None
        if func.attr == "translate" and call.args and isinstance(call.args[0], ast.Constant):
            if isinstance(call.args[0].value, str):
                return 1, call.args[0].value
    return None


def _call_args(call, params) -> dict[int, ast.AST]:
    """Arguments of ``call`` by parameter position (positional and keyword)."""
    args = {i: node for i, node in enumerate(call.args) if not isinstance(node, ast.Starred)}
    for kw in call.keywords:
        if kw.arg is not None and params and kw.arg in params:
            args[params.index(kw.arg)] = kw.value
    return args


class _Names:
    """String literals a name can hold: ``NAME = "..."``, list/tuple constants, and
    loop variables over literal sequences (``for a, (b, c) in enumerate(LIST)``)."""

    def __init__(self, scope_node, outer=None):
        self.outer = outer
        self.values: dict[str, set[str]] = {}
        self.sequences: dict[str, list] = {}
        body = scope_node.body if hasattr(scope_node, "body") else []
        nodes = list(_walk_scope(body))
        for node in nodes:  # constants first: loops may iterate over them
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name):
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        self.sequences[target.id] = node.value.elts
                    else:
                        self._store(target.id, _constants(node.value))
        for node in nodes:
            if isinstance(node, (ast.For, ast.comprehension)):
                for item in self._items(node.iter) or []:
                    self._bind(node.target, item)

    def _store(self, name, texts):
        if texts:
            self.values.setdefault(name, set()).update(texts)

    def _items(self, iterable):
        if isinstance(iterable, (ast.List, ast.Tuple, ast.Set)):
            return iterable.elts
        if isinstance(iterable, ast.Name):
            return self.sequence(iterable.id)
        if (
            isinstance(iterable, ast.Call)
            and isinstance(iterable.func, ast.Name)
            and iterable.func.id == "enumerate"
            and iterable.args
        ):
            inner = self._items(iterable.args[0])
            # enumerate yields (index, item): only the item can be a text
            return (
                None
                if inner is None
                else [ast.Tuple(elts=[ast.Constant(0), item]) for item in inner]
            )
        return None

    def _bind(self, target, value):
        if isinstance(target, ast.Name):
            self._store(target.id, _constants(value))
        elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
            if len(target.elts) == len(value.elts):
                for t, v in zip(target.elts, value.elts):
                    self._bind(t, v)

    def sequence(self, name):
        if name in self.sequences:
            return self.sequences[name]
        return self.outer.sequence(name) if self.outer else None

    def get(self, name) -> set[str]:
        if name in self.values:
            return self.values[name]
        return self.outer.get(name) if self.outer else set()


def _walk_scope(body):
    """Nodes of a scope, without descending into nested functions or classes."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(
                child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
            ):
                stack.append(child)


def _constants(node) -> list[str]:
    """The string(s) of a literal, or of ``"a" if x else "b"``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _constants(node.body) + _constants(node.orelse)
    return []


def _literals(node, names=None) -> list[str]:
    """The string(s) a source argument can be: a literal, ``"a" if x else "b"``, or a
    name that holds literals (see :class:`_Names`)."""
    texts = _constants(node)
    if isinstance(node, ast.IfExp):
        texts = _literals(node.body, names) + _literals(node.orelse, names)
    elif isinstance(node, ast.Name) and names is not None:
        texts = sorted(names.get(node.id))
    return texts


def _forwarders(tree):
    """Functions that pass a parameter on to a translate call (directly or through
    another such function).

    Returns ``(methods, plain)``: ``{(class, name): (params, {position: {contexts}})}``
    for functions in a class body (called as ``self.name(...)``; ``params`` without
    ``self``/``cls``) and ``{name: (...)}`` for module-level and nested functions.
    Context None: the class the call is in.
    """
    defs = []  # (class, defined directly in the class body, function node)

    class Defs(ast.NodeVisitor):
        def __init__(self):
            self.stack: list[tuple[str, str]] = []

        def visit_ClassDef(self, node):
            self.stack.append(("class", node.name))
            self.generic_visit(node)
            self.stack.pop()

        def visit_FunctionDef(self, node):
            classes = [name for kind, name in self.stack if kind == "class"]
            member = bool(self.stack) and self.stack[-1][0] == "class"
            defs.append((classes[-1] if classes else "", member, node))
            self.stack.append(("func", node.name))
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

    Defs().visit(tree)
    methods: dict = {}
    plain: dict = {}
    for cls, member, fn in defs:
        params = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
        bound = member and params[:1] in (["self"], ["cls"])
        table, key = (methods, (cls, fn.name)) if member else (plain, fn.name)
        table[key] = (params[1:] if bound else params, {})

    def lookup(cls, call):
        func = call.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in ("self", "cls")
        ):
            return methods.get((cls, func.attr))
        if isinstance(func, ast.Name):
            return plain.get(func.id)
        return None

    changed = True
    while changed:  # to a fixpoint: helpers calling helpers; the sets only grow
        changed = False
        for cls, member, fn in defs:
            table, key = (methods, (cls, fn.name)) if member else (plain, fn.name)
            params, forwarded = table[key]
            for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call)):
                targets: dict = {}
                sink = _sink(call)
                if sink is not None:
                    targets.setdefault(sink[0], set()).add(sink[1])
                    by_position = dict(enumerate(call.args))
                else:
                    target = lookup(cls, call)
                    if target is None:
                        continue
                    for position, contexts in target[1].items():
                        targets.setdefault(position, set()).update(contexts)
                    by_position = _call_args(call, target[0])
                for position, contexts in targets.items():
                    arg = by_position.get(position)
                    if isinstance(arg, ast.Name) and arg.id in params:
                        known = forwarded.setdefault(params.index(arg.id), set())
                        if not contexts <= known:
                            known.update(contexts)
                            changed = True
    return methods, plain


def _collect_marked(path: Path) -> dict[str, set[str]]:
    """Strings the app translates that lupdate cannot see in ``path``.

    lupdate reads literal ``self.tr("...")`` / ``QCoreApplication.translate(ctx,
    "...")`` itself.  This collects the rest: ``bind()`` sources, the module
    helpers ``_t`` / ``_rb`` / ``_translate_report_text``, conditional sources
    (``"a" if x else "b"``), translate calls inside f-strings, names that hold
    literals (constants, loop variables over literal lists), and helper functions
    that pass their text argument on to one of those (positional or keyword).
    """
    found: dict[str, set[str]] = {}
    tree = ast.parse(path.read_text(encoding="utf-8"))
    methods, plain = _forwarders(tree)

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.stack: list[str] = []
            self.in_fstring = 0
            self.names = _Names(tree)

        def visit_ClassDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        def visit_FunctionDef(self, node):
            outer, self.names = self.names, _Names(node, self.names)
            self.generic_visit(node)
            self.names = outer

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_JoinedStr(self, node):
            self.in_fstring += 1
            self.generic_visit(node)
            self.in_fstring -= 1

        def add(self, node, context):
            for text in _literals(node, self.names):
                _add(found, context, text)

        def visit_Call(self, node):
            cls = self.stack[-1] if self.stack else ""
            func = node.func
            sink = _sink(node)
            if sink is not None and sink[0] < len(node.args):
                index, context = sink
                source = node.args[index]
                is_tr = isinstance(func, ast.Attribute)
                # lupdate finds literal self.tr / translate itself, except inside f-strings
                if not (is_tr and isinstance(source, ast.Constant) and not self.in_fstring):
                    self.add(source, context or cls)
            target = None
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in ("self", "cls")
            ):
                target = methods.get((cls, func.attr))
            elif isinstance(func, ast.Name):
                target = plain.get(func.id)
            if target is not None:
                params, forwarded = target
                args = _call_args(node, params)
                for position, contexts in forwarded.items():
                    if position in args:
                        for context in contexts:
                            self.add(args[position], context or cls)
            # helpers defined in another module (mixins): known names
            if isinstance(func, ast.Attribute) and func.attr in _HELPERS and node.args:
                self.add(node.args[0], cls)
            elif isinstance(func, ast.Attribute) and func.attr == "_side_heading" and node.args:
                self.add(node.args[0], cls)
            elif isinstance(func, ast.Attribute) and func.attr == "_field" and len(node.args) >= 4:
                self.add(node.args[3], cls)
                if len(node.args) >= 5:
                    self.add(node.args[4], cls)
            self.generic_visit(node)

    Visitor().visit(tree)
    return found


def _tr_lines(text: str) -> list[str]:
    """One ``self.tr`` call, with every source line at most 100 characters."""
    literal = json.dumps(text, ensure_ascii=False)
    one = f"        self.tr({literal})"
    if len(one) <= 100:
        return [one]
    parts: list[str] = []
    rest = text
    while rest:
        fit = 1
        for size in range(1, len(rest) + 1):
            if len(json.dumps(rest[:size], ensure_ascii=False)) <= 88:
                fit = size
            else:
                break
        parts.append(json.dumps(rest[:fit], ensure_ascii=False))
        rest = rest[fit:]
    return ["        self.tr(", *[f"            {part}" for part in parts], "        )"]


def write_extract_catalog() -> None:
    """Record bind() / helper literals so lupdate can see them."""
    found: dict[str, set[str]] = {}
    for path in source_files():
        if path == EXTRACT or not path.is_file():
            continue
        for context, texts in _collect_marked(path).items():
            found.setdefault(context, set()).update(texts)
    # written in the repository's code style (double quotes, two blank lines)
    lines = [
        "# OptiGeoS BHE Planning Tool",
        "# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)",
        "# SPDX-License-Identifier: GPL-3.0-or-later",
        '"""Generated by scripts/translations.py. Do not edit."""',
        "",
        "from PySide6.QtCore import QObject",
    ]
    for context in sorted(found):
        lines += ["", "", f"class {context}(QObject):", "    def _extract(self):"]
        for text in sorted(found[context]):
            lines += _tr_lines(text)
    if not found:
        lines += ["", "", "class _Empty(QObject):", "    pass"]
    EXTRACT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _tool(name: str) -> list[str]:
    exe = shutil.which(name)
    if exe:
        return [exe]
    scripts = Path(sys.executable).with_name("Scripts")
    candidate = scripts / f"{name}.exe"
    if candidate.is_file():
        return [str(candidate)]
    raise SystemExit(f"Could not find {name}. Install PySide6 and run this with that Python.")


def update() -> None:
    (ROOT / "translations").mkdir(exist_ok=True)
    write_extract_catalog()
    cmd = _tool("pyside6-lupdate") + [str(path) for path in source_files()]
    cmd += ["-ts"] + [str(path) for path in TS_FILES]
    subprocess.run(cmd, check=True, cwd=ROOT)


def release() -> None:
    de = ROOT / "translations" / "app_de.ts"
    qm = ROOT / "translations" / "app_de.qm"
    subprocess.run(_tool("pyside6-lrelease") + [str(de), "-qm", str(qm)], check=True, cwd=ROOT)


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "release"
    if action == "update":
        update()
    elif action == "release":
        release()
    else:
        raise SystemExit("Use: python scripts/translations.py update|release")


if __name__ == "__main__":
    main()
