# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check Python files for an agreed subset of pylint's messages (pylint is not installed).

Usage (from the project root):

    python scripts/lint_subset.py                     # main.py and gui/ (the code_review targets)
    python scripts/lint_subset.py gui/core/project.py gui/widgets
    python scripts/lint_subset.py --json findings.json

pylint cannot be installed on every machine the app is built on, so this script reads
the code with Python's own parser (standard library only) and reports the messages
the project agreed to keep at zero in ``main.py`` and ``gui/`` (batch T3):

    W0718 broad-exception-caught     W0702 bare-except            W0719 broad-exception-raised
    C0415 import-outside-toplevel    R0401 cyclic-import          W0611 unused-import
    W0603 global-statement           W0212 protected-access       W1514 unspecified-encoding
    W1203 logging-fstring-interp.    W0640 cell-var-from-loop     W0107 unnecessary-pass
    C0114/C0115/C0116 missing module / class / function docstring C0301 line-too-long

It follows pylint's rules as far as a parser can see them: the settings of
``[tool.pylint]`` in pyproject.toml (``ignore``, ``max-line-length``,
``ignore-long-lines``, ``disable``, ``exclude-protected``), ``# pylint: disable=…`` on
a line (a ``def`` / ``class`` / block header line: the whole block), on a line of its
own (the rest of the block it is in; at the top of a module: the rest of the module),
``# pylint: disable-next=…`` (the next line) and ``enable``.  A cyclic import counts
only the import lines that do not disable cyclic-import (as pylint drops such an edge).
What it cannot see (inferred types, methods a Qt base class defines: a camelCase
method of a class with a Qt base counts as an override) is approximated; real pylint
may report more (``python scripts/code_review.py`` with requirements-dev.txt).

Prints every finding as ``file:line: ID symbol (detail)`` and the counts.  Exit code
0 when nothing is found, 1 otherwise, 2 for a path that does not exist.
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import sys
import tokenize
from collections import Counter, defaultdict

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11: the defaults below
    tomllib = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATHS = ("main.py", "gui")

#: the agreed messages: id -> pylint's symbolic name
MESSAGES = {
    "W0718": "broad-exception-caught",
    "W0702": "bare-except",
    "W0719": "broad-exception-raised",
    "C0415": "import-outside-toplevel",
    "R0401": "cyclic-import",
    "W0611": "unused-import",
    "W0603": "global-statement",
    "W0212": "protected-access",
    "W1514": "unspecified-encoding",
    "W1203": "logging-fstring-interpolation",
    "W0640": "cell-var-from-loop",
    "W0107": "unnecessary-pass",
    "C0114": "missing-module-docstring",
    "C0115": "missing-class-docstring",
    "C0116": "missing-function-docstring",
    "C0301": "line-too-long",
}
_IDS = {symbol: mid for mid, symbol in MESSAGES.items()}
_IDS.update({"broad-except": "W0718"})  # the name before pylint 2.16

# pylint's defaults where pyproject.toml says nothing
_DEFAULT_IGNORE = ("CVS",)
_DEFAULT_LONG_LINES = r"^\s*(# )?<?https?://\S+>?$"
_DEFAULT_EXCLUDE_PROTECTED = ("_asdict", "_fields", "_replace", "_source", "_make", "os._exit")
_OVERGENERAL = ("Exception", "BaseException")
_NO_DOCSTRING = re.compile(r"^_")
_LOG_METHODS = ("debug", "info", "warning", "warn", "error", "exception", "critical", "log")
# methods a Qt base class defines whose name has no capital (a class with a Qt base that
# defines one overrides it: no docstring needed, as pylint sees the override)
_QT_LOWER_METHODS = frozenset((
    "accept", "clear", "close", "data", "done", "event", "exec", "fixup", "flags", "hide",
    "move", "open", "paint", "reject", "resize", "run", "show", "start", "stop", "text",
    "update", "validate", "value",
))
_CAMEL = re.compile(r"^[a-z]+[A-Z]\w*$")

_PRAGMA = re.compile(r"#\s*pylint:\s*(disable-next|disable|enable|skip-file)\b\s*=?\s*([\w\-, ]*)")
# pylint measures a long line without its pragma (format checker, OPTION_RGX)
_PRAGMA_TEXT = re.compile(r"#[^#\n]*?\bpylint:\s*[^;#\n]+")
_COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)
if hasattr(ast, "TryStar"):
    _COMPOUND += (ast.TryStar,)
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def message_ids(names: str) -> set:
    """The agreed message ids named in a pragma or a setting ("all": every one)."""
    out = set()
    for part in names.split(","):
        part = part.strip()
        if not part:
            continue
        if part == "all":
            out.update(MESSAGES)
        elif part in MESSAGES:
            out.add(part)
        elif part in _IDS:
            out.add(_IDS[part])
    return out


def load_config(root: str) -> dict:
    """The pylint settings of ``pyproject.toml`` this check uses."""
    config = {
        "ignore": set(_DEFAULT_IGNORE),
        "max_line_length": 100,
        "ignore_long_lines": re.compile(_DEFAULT_LONG_LINES),
        "disabled": set(),
        "exclude_protected": set(_DEFAULT_EXCLUDE_PROTECTED),
    }
    path = os.path.join(root, "pyproject.toml")
    if tomllib is None or not os.path.isfile(path):
        return config
    with open(path, "rb") as handle:
        pylint = tomllib.load(handle).get("tool", {}).get("pylint", {})
    main = pylint.get("main", {})
    if "ignore" in main:
        config["ignore"] = set(main["ignore"])
    form = pylint.get("format", {})
    config["max_line_length"] = int(form.get("max-line-length", config["max_line_length"]))
    if form.get("ignore-long-lines"):
        config["ignore_long_lines"] = re.compile(form["ignore-long-lines"])
    disabled = pylint.get("messages control", {}).get("disable", [])
    config["disabled"] = message_ids(",".join(disabled))
    classes = pylint.get("classes", {})
    if "exclude-protected" in classes:
        config["exclude_protected"] = set(classes["exclude-protected"])
    return config


def module_name(rel: str) -> str:
    """``gui/core/project.py`` -> ``gui.core.project`` (a package's ``__init__``: the package)."""
    rel = rel.replace("\\", "/")
    if rel.endswith("/__init__.py"):
        rel = rel[: -len("/__init__.py")]
    elif rel.endswith(".py"):
        rel = rel[:-3]
    return rel.replace("/", ".")


class FileCheck:
    """The findings of one file (``hits``: ``[(id, line, detail)]``) and its imports."""

    def __init__(self, path: str, rel: str, config: dict, classes: dict, source: str,
                 tree: ast.Module):
        self.path, self.rel, self.config, self.classes = path, rel, config, classes
        self.module = module_name(rel)
        self.source = source
        self.lines = self.source.splitlines()
        self.tree = tree
        self.nodes = list(ast.walk(tree))   # every node once (walking is the slow part)
        self.hits: list = []
        self.skip = False
        self.parents = {}
        for node in self.nodes:
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self.scopes = [node for node in self.nodes if isinstance(node, _SCOPES)]
        self.ranges = defaultdict(list)  # id -> [(first line, last line)] where it is disabled
        self._starts = {}                # line -> outermost statement starting there
        for node in self.nodes:
            if isinstance(node, ast.stmt):
                old = self._starts.get(node.lineno)
                if old is None or node.end_lineno > old.end_lineno:
                    self._starts[node.lineno] = node
        self._read_pragmas()

    # -- pragmas -----------------------------------------------------------------
    def _read_pragmas(self) -> None:
        logical = []      # (line, column) where each logical line starts
        pragmas = []      # (line, column, standalone, action, ids)
        new_line = True
        tokens = tokenize.generate_tokens(io.StringIO(self.source).readline)
        skip = (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT,
                tokenize.ENCODING, tokenize.ENDMARKER)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                for match in _PRAGMA.finditer(tok.string):
                    action = match.group(1)
                    if action == "skip-file":
                        self.skip = True
                        continue
                    ids = message_ids(match.group(2))
                    if ids:
                        line = tok.start[0]
                        standalone = self.lines[line - 1].strip().startswith("#")
                        pragmas.append((line, tok.start[1], standalone, action, ids))
            if tok.type == tokenize.NEWLINE:
                new_line = True
            elif new_line and tok.type not in skip:
                logical.append(tok.start)
                new_line = False
        last = len(self.lines)
        for line, column, standalone, action, ids in pragmas:
            if action == "disable-next":
                first, end = self._statement_range(line + 1)
            elif not standalone:
                first, end = self._statement_range(line)
            else:
                end = next((row - 1 for row, col in logical if row > line and col < column), last)
                first = self._block_start(line, column)
            for mid in ids:
                if action == "enable":
                    # a standalone enable ends what was disabled before it
                    self.ranges[mid] = [(a, min(b, line - 1)) if a < line <= b else (a, b)
                                        for a, b in self.ranges[mid]]
                else:
                    self.ranges[mid].append((first, end))

    def _statement_range(self, line: int) -> tuple:
        """The lines a pragma on ``line`` covers: a def / class its whole node, a block
        header its block, a statement its lines, anything else that line."""
        node = self._starts.get(line)
        if node is None:
            return line, line
        if isinstance(node, _SCOPES):
            return line, node.end_lineno
        if isinstance(node, _COMPOUND) and node.body:
            return line, node.body[-1].end_lineno
        return line, node.end_lineno

    def _block_start(self, line: int, column: int) -> int:
        """A standalone pragma before every statement of a def / class body (after the
        docstring) covers the def / class line too (pylint: "first child")."""
        for node in self.scopes:
            if not node.body:
                continue
            if not node.lineno < line <= node.end_lineno or column <= node.col_offset:
                continue
            body = node.body
            if ast.get_docstring(node) is not None:
                body = body[1:]
            if all(stmt.lineno > line for stmt in body):
                return node.lineno
        return line

    def disabled(self, mid: str, line: int) -> bool:
        """``mid`` is disabled on ``line`` (a pragma or pyproject.toml)."""
        if mid in self.config["disabled"]:
            return True
        return any(a <= line <= b for a, b in self.ranges.get(mid, ()))

    def add(self, mid: str, line: int, detail: str = "") -> None:
        if not self.disabled(mid, line):
            self.hits.append((mid, line, detail))

    # -- helpers -----------------------------------------------------------------
    def scope_of(self, node):
        """The nearest enclosing function, class or the module."""
        parent = self.parents.get(node)
        while parent is not None and not isinstance(parent, (*_SCOPES, ast.Module)):
            parent = self.parents.get(parent)
        return parent

    def enclosing(self, node, kinds):
        parent = self.parents.get(node)
        while parent is not None:
            if isinstance(parent, kinds):
                yield parent
            parent = self.parents.get(parent)

    def _docstring_nodes(self) -> set:
        out = set()
        for node in [self.tree, *self.scopes]:
            if node.body:
                first = node.body[0]
                if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                        and isinstance(first.value.value, str)):
                    out.add(first.value)
        return out

    # -- checks ------------------------------------------------------------------
    def run(self) -> None:
        if self.skip:
            return
        self.check_lines()
        tree = self.tree
        if tree.body and ast.get_docstring(tree) is None:
            self.add("C0114", 1)
        for node in self.nodes:
            if isinstance(node, ast.ExceptHandler):
                self.check_handler(node)
            elif isinstance(node, ast.Raise):
                self.check_raise(node)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                if not isinstance(self.scope_of(node), ast.Module):
                    self.add("C0415", node.lineno, _import_text(node))
            elif isinstance(node, ast.Global):
                self.add("W0603", node.lineno, ", ".join(node.names))
            elif isinstance(node, ast.Call):
                self.check_call(node)
            elif isinstance(node, ast.Attribute):
                self.check_attribute(node)
            elif isinstance(node, ast.Pass):
                self.check_pass(node)
            elif isinstance(node, ast.ClassDef):
                if ast.get_docstring(node) is None and not _NO_DOCSTRING.match(node.name):
                    self.add("C0115", node.lineno, node.name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.check_function(node)
        self.check_unused_imports()
        self.check_cell_vars()

    def check_lines(self) -> None:
        limit = self.config["max_line_length"]
        ignore = self.config["ignore_long_lines"]
        for number, text in enumerate(self.lines, start=1):
            match = _PRAGMA_TEXT.search(text)
            if match:
                text = text[: match.start()].rstrip() + text[match.end():]
            text = text.rstrip()
            if len(text) > limit and not ignore.search(text):
                self.add("C0301", number, f"{len(text)}/{limit}")

    def check_handler(self, node) -> None:
        if any(isinstance(stmt, ast.Raise) for stmt in node.body):
            return   # the handler raises again (pylint's _is_raising): no finding
        if node.type is None:
            self.add("W0702", node.lineno)
            return
        types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
        for kind in types:
            name = kind.id if isinstance(kind, ast.Name) else (
                kind.attr if isinstance(kind, ast.Attribute) else None)
            if name in _OVERGENERAL:
                self.add("W0718", node.lineno, name)

    def check_raise(self, node) -> None:
        exc = node.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        if isinstance(exc, ast.Name) and exc.id in _OVERGENERAL:
            self.add("W0719", node.lineno, exc.id)

    def check_call(self, node) -> None:
        func = node.func
        keywords = {kw.arg for kw in node.keywords}
        if isinstance(func, ast.Name) and func.id == "open":
            mode = node.args[1] if len(node.args) > 1 else next(
                (kw.value for kw in node.keywords if kw.arg == "mode"), None)
            text_mode = mode is None or (isinstance(mode, ast.Constant)
                                         and isinstance(mode.value, str) and "b" not in mode.value)
            if text_mode and "encoding" not in keywords and len(node.args) < 4:
                self.add("W1514", node.lineno, "open")
        elif isinstance(func, ast.Attribute) and func.attr in ("read_text", "write_text"):
            given = 1 if func.attr == "read_text" else 2
            if "encoding" not in keywords and len(node.args) < given:
                self.add("W1514", node.lineno, func.attr)
        if isinstance(func, ast.Attribute) and func.attr in _LOG_METHODS:
            index = 1 if func.attr == "log" else 0
            receiver = func.value
            name = receiver.id if isinstance(receiver, ast.Name) else (
                receiver.attr if isinstance(receiver, ast.Attribute) else "")
            if ("log" in name.lower() and len(node.args) > index
                    and isinstance(node.args[index], ast.JoinedStr)):
                self.add("W1203", node.lineno, func.attr)

    def check_attribute(self, node) -> None:
        name = node.attr
        if not isinstance(node.ctx, ast.Load) or not name.startswith("_") or name == "_":
            return
        if name.startswith("__") and name.endswith("__"):
            return
        value = node.value
        excluded = self.config["exclude_protected"]
        if name in excluded or (isinstance(value, ast.Name) and f"{value.id}.{name}" in excluded):
            return
        if isinstance(value, ast.Name) and value.id in ("self", "cls"):
            return
        if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id in ("super", "type")):
            return   # super()._x, type(self)._x
        classes = list(self.enclosing(node, ast.ClassDef))
        if classes:
            if isinstance(value, ast.Name):
                for klass in classes:
                    bases = {b.id if isinstance(b, ast.Name) else getattr(b, "attr", None)
                             for b in klass.bases}
                    if value.id == klass.name or value.id in bases:
                        return   # Klass._x / Base._x inside Klass
            frame = next(self.enclosing(node, (ast.FunctionDef, ast.AsyncFunctionDef)), None)
            if frame is not None and frame.name.startswith("__") and frame.name.endswith("__"):
                return   # inside a special method (pylint's default)
            method = self._method_of(node)
            if method is not None:
                args = method.args.posonlyargs + method.args.args
                if args and isinstance(value, ast.Name) and value.id == args[0].arg:
                    return   # the method's first parameter
        self.add("W0212", node.lineno, name)

    def _method_of(self, node):
        """The nearest enclosing function defined directly in a class body, or None."""
        for function in self.enclosing(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if isinstance(self.parents.get(function), ast.ClassDef):
                return function
        return None

    def check_pass(self, node) -> None:
        parent = self.parents.get(node)
        for field in ("body", "orelse", "finalbody"):
            block = getattr(parent, field, None)
            if isinstance(block, list) and node in block and len(block) > 1:
                self.add("W0107", node.lineno)
                return

    def check_function(self, node) -> None:
        if _NO_DOCSTRING.match(node.name) or ast.get_docstring(node) is not None:
            return
        parent = self.parents.get(node)
        if isinstance(parent, ast.Module):
            self.add("C0116", node.lineno, node.name)
            return
        if not isinstance(parent, ast.ClassDef):
            return   # a nested function: pylint does not ask for a docstring
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Attribute) and decorator.attr in ("setter", "deleter"):
                return
            if isinstance(decorator, ast.Name) and decorator.id == "overload":
                return
        if self.overrides(parent, node.name):
            return
        self.add("C0116", node.lineno, node.name)

    def overrides(self, klass, name: str) -> bool:
        """``name`` is defined by a base class of ``klass`` (as far as it can be seen)."""
        seen = set()
        todo = [_base_name(b) for b in klass.bases]
        external = False
        while todo:
            base = todo.pop()
            if base is None or base in seen or base == "object":
                continue
            seen.add(base)
            info = self.classes.get(base)
            if info is None:
                external = True   # a library class (Qt): its methods are not known here
                continue
            if name in info["methods"]:
                return True
            todo.extend(info["bases"])
        return external and (bool(_CAMEL.match(name)) or name in _QT_LOWER_METHODS)

    def check_unused_imports(self) -> None:
        strings = set()
        docstrings = self._docstring_nodes()
        for node in self.nodes:
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node not in docstrings and len(node.value) < 200):
                strings.update(re.findall(r"[A-Za-z_]\w*", node.value))
        if os.path.basename(self.path) == "__init__.py":
            return   # pylint's init-import: an __init__ re-exports
        scopes = defaultdict(dict)   # scope node -> {name: line}
        for node in self.nodes:
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                continue
            scope = self.scope_of(node)
            if isinstance(scope, ast.ClassDef):
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                if alias.asname and alias.asname == alias.name:
                    continue   # "import x as x": an explicit re-export
                bound = (alias.asname or alias.name).split(".")[0]
                scopes[scope][bound] = node.lineno
        for scope, names in scopes.items():
            inside = self.nodes if scope is self.tree else ast.walk(scope)
            used = {n.id for n in inside if isinstance(n, ast.Name)
                    and not isinstance(n.ctx, ast.Store)}
            for name, line in names.items():
                if name not in used and name not in strings:
                    self.add("W0611", line, name)

    def check_cell_vars(self) -> None:
        for loop in self.nodes:
            if not isinstance(loop, (ast.For, ast.AsyncFor)):
                continue
            targets = {n.id for n in ast.walk(loop.target) if isinstance(n, ast.Name)}
            for stmt in loop.body:
                for node in ast.walk(stmt):
                    if not isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    args = node.args
                    params = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
                    params.update(a.arg for a in (args.vararg, args.kwarg) if a is not None)
                    body = node.body if isinstance(node.body, list) else [node.body]
                    for part in body:
                        for name in ast.walk(part):
                            if (isinstance(name, ast.Name) and isinstance(name.ctx, ast.Load)
                                    and name.id in targets and name.id not in params):
                                self.add("W0640", name.lineno, name.id)

    # -- imports for the cycle check ------------------------------------------------
    def import_edges(self, known: set):
        """``(target module, line)`` of every import of a module in ``known`` (imports
        under ``if TYPE_CHECKING`` left out)."""
        for node in self.nodes:
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if any(isinstance(p, ast.If) and "TYPE_CHECKING" in ast.unparse(p.test)
                   for p in self.enclosing(node, ast.If)):
                continue
            for target in _resolve(self.module, self.rel, node, known):
                if target != self.module:
                    yield target, node.lineno


def _base_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _import_text(node) -> str:
    if isinstance(node, ast.Import):
        return ", ".join(a.name for a in node.names)
    return "." * node.level + (node.module or "")


def _resolve(module: str, rel: str, node, known: set) -> list:
    """The modules of ``known`` an import statement imports."""
    out = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            name = alias.name
            while name and name not in known:
                name = name.rpartition(".")[0]
            if name:
                out.append(name)
        return out
    base = node.module or ""
    if node.level:
        package = module.split(".")
        if not rel.replace("\\", "/").endswith("/__init__.py"):
            package = package[:-1]
        package = package[: len(package) - (node.level - 1)] if node.level > 1 else package
        base = ".".join(package + ([base] if base else []))
    for alias in node.names:
        candidate = f"{base}.{alias.name}" if base else alias.name
        if candidate in known:
            out.append(candidate)
            continue
        name = base
        while name and name not in known:
            name = name.rpartition(".")[0]
        if name:
            out.append(name)
    return out


def _cycles(graph: dict) -> list:
    """The strongly connected components of more than one module (Tarjan)."""
    index, low, stack, on_stack, found = {}, {}, [], set(), []
    counter = [0]

    def visit(start):
        work = [(start, iter(sorted(graph.get(start, ()))))]
        index[start] = low[start] = counter[0]
        counter[0] += 1
        stack.append(start)
        on_stack.add(start)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter[0]
                    counter[0] += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(graph.get(child, ())))))
                    advanced = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1:
                    found.append(sorted(component))

    for vertex in sorted(graph):
        if vertex not in index:
            visit(vertex)
    return found


def collect_files(paths, root: str, ignore: set) -> list:
    """The ``.py`` files of ``paths`` (files or folders, relative to ``root``) that the
    ``ignore`` names (base names of files or folders) leave."""
    files = []
    for given in paths:
        full = given if os.path.isabs(given) else os.path.join(root, given)
        if os.path.isfile(full):
            if os.path.basename(full) not in ignore:
                files.append(os.path.normpath(full))
            continue
        if not os.path.isdir(full):
            raise FileNotFoundError(given)
        for folder, dirs, names in os.walk(full):
            dirs[:] = sorted(d for d in dirs if d not in ignore)
            for name in sorted(names):
                if name.endswith(".py") and name not in ignore:
                    files.append(os.path.normpath(os.path.join(folder, name)))
    return sorted(set(files))


def lint(paths, root: str = ROOT) -> dict:
    """Run the check: ``{"findings": [...], "counts": {...}, "cycles": [...], "files": n}``."""
    config = load_config(root)
    files = collect_files(paths, root, config["ignore"])
    trees = []
    for path in files:
        rel = os.path.relpath(path, root).replace("\\", "/")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        trees.append((path, rel, source, ast.parse(source, filename=path)))
    classes = {}
    for _path, _rel, _source, tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                info = classes.setdefault(node.name, {"bases": [], "methods": set()})
                info["bases"] += [b for b in (_base_name(x) for x in node.bases) if b]
                info["methods"].update(n.name for n in node.body
                                       if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
    checks = []
    for path, rel, source, tree in trees:
        check = FileCheck(path, rel, config, classes, source, tree)
        check.run()
        checks.append(check)
    findings = []
    for check in checks:
        for mid, line, detail in sorted(check.hits, key=lambda hit: (hit[1], hit[0])):
            findings.append({"file": check.rel, "line": line, "id": mid,
                             "symbol": MESSAGES[mid], "detail": detail})
    cycles = []
    if "R0401" not in config["disabled"]:
        known = {check.module for check in checks}
        by_module = {check.module: check for check in checks}
        graph = defaultdict(set)
        for check in checks:
            for target, line in check.import_edges(known):
                if not check.disabled("R0401", line):
                    graph[check.module].add(target)
        cycles = _cycles(graph)
        for cycle in cycles:
            first = by_module[cycle[0]]
            findings.append({"file": first.rel, "line": 1, "id": "R0401",
                             "symbol": MESSAGES["R0401"], "detail": " -> ".join(cycle)})
    counts = Counter(f["id"] for f in findings)
    return {"findings": findings, "counts": dict(sorted(counts.items())), "cycles": cycles,
            "files": len(files)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", help="files or folders (default: main.py gui)")
    parser.add_argument("--json", metavar="FILE", help="also write the findings as JSON")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        result = lint(args.paths or DEFAULT_PATHS)
    except FileNotFoundError as missing:
        print(f"no such file or folder: {missing}")
        return 2
    for finding in result["findings"]:
        detail = f" ({finding['detail']})" if finding["detail"] else ""
        print(f"{finding['file']}:{finding['line']}: {finding['id']} {finding['symbol']}{detail}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=1)
    total = len(result["findings"])
    counts = ", ".join(f"{mid} {n}" for mid, n in result["counts"].items()) or "none"
    print(f"{total} finding(s) in {result['files']} file(s): {counts}")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
