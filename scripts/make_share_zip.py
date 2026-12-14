# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the installation package: a zip of the program folder (batch P2, item 8; the asset
of a GitHub release since the public release).

    python -B scripts/make_share_zip.py [OUT.zip]

The zip holds the files tracked in git, read from this folder (the bytes as they are, so
the .bat files keep their CRLF), under one top folder ``OptiGeoS/``.  It leaves out what
:data:`EXCLUDE` names: every project file (``*.optigeos``; the example project and the
reference projects in ``test/`` stay in the repository for the checks and the manual's
pictures), ``runs/``, ``logs/``, ``backup/``, ``notes/``, ``tool requirements/`` and
presentations.  Default OUT: ``OptiGeoS_share_<date>.zip`` in the folder above the program
folder.  An existing OUT is never overwritten.

The script stops (exit 1) when the folder has new files that are not in git (and not left
out), so no private file is shipped and no new program file is silently missing: commit
them (or leave them out in ``.git/info/exclude``) and run again.  The written zip is read
back (no broken entry, nothing of :data:`EXCLUDE`, the files the installation needs); a
failed read-back deletes it.  Needs git on PATH (Git Bash).
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
#: the top folder in the zip
TOP = "OptiGeoS"
#: left out of the package, matched on the repository-relative path (case-insensitive):
#: a pattern ending in "/" is a folder at the top of the repository, any other a file name
#: anywhere; with the text of the summary line
EXCLUDE = (
    (".git/", "git data (.git/)"),
    ("runs/", "run results (runs/)"),
    ("logs/", "logs (logs/)"),
    ("backup/", "backups (backup/)"),
    ("notes/", "notes (notes/)"),
    ("tool requirements/", "requirement documents (tool requirements/)"),
    ("*.optigeos*", "project files (*.optigeos)"),
    ("*.pptx", "presentations (*.pptx)"),
    ("Test 22*", "local test files (Test 22*)"),
)
#: files the installation needs; the read-back checks them (and one file under docs/manual/)
REQUIRED = (
    "main.py",
    "install_windows.bat",
    "start_optigeos.bat",
    "requirements.txt",
    "requirements-lock.txt",
    "translations/app_de.qm",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
)


def excluded(path: str) -> Optional[str]:
    """The :data:`EXCLUDE` pattern that leaves ``path`` (relative to the repository) out,
    None when it is shipped."""
    low = path.replace("\\", "/").lower()
    name = low.rsplit("/", 1)[-1]
    for pattern, _text in EXCLUDE:
        pat = pattern.lower()
        if pat.endswith("/"):
            if low.startswith(pat):
                return pattern
        elif fnmatch.fnmatchcase(name, pat):
            return pattern
    return None


def _git_files(root: Path, *args: str) -> list:
    """The paths ``git ls-files -z <args>`` lists in ``root``."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", *args],
        capture_output=True, check=True,
    ).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def list_files(root: Path) -> tuple:
    """``(tracked, new)``: the files tracked in git that exist in ``root`` and the new files
    git does not ignore (both relative, "/"-separated, not yet filtered by :data:`EXCLUDE`)."""
    tracked = [p for p in _git_files(root, "--cached") if (root / p).is_file()]
    new = _git_files(root, "--others", "--exclude-standard")
    return sorted(set(tracked)), sorted(new)


def _read_back(zip_path: Path) -> list:
    """The problems of a written zip (empty: fine)."""
    problems = []
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad is not None:
            problems.append(f"broken entry: {bad}")
        names = zf.namelist()
    prefix = TOP + "/"
    rel = [n[len(prefix):] for n in names if n.startswith(prefix)]
    if len(rel) != len(names):
        problems.append(f"entries outside {prefix}: {len(names) - len(rel)}")
    for name in rel:
        if excluded(name):
            problems.append(f"left-out file in the zip: {name}")
    lower = {n.lower() for n in rel}
    for need in REQUIRED:
        if need.lower() not in lower:
            problems.append(f"missing: {need}")
    if not any(n.startswith("docs/manual/") for n in lower):
        problems.append("missing: the manual (docs/manual/)")
    return problems


def build(root: Path, out: Path, files: list) -> int:
    """Write ``files`` (relative to ``root``) minus :data:`EXCLUDE` to the zip ``out`` and
    read it back; 0 on success, 1 when ``out`` exists or the read-back fails."""
    if out.exists():
        print(f"{out} exists; give another file name")
        return 1
    keep, left = [], {}
    for path in sorted(set(files)):
        pattern = excluded(path)
        if pattern:
            left[pattern] = left.get(pattern, 0) + 1
        else:
            keep.append(path)
    part = out.with_name(out.name + ".part")
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
            for path in keep:
                zf.write(root / path, f"{TOP}/{path}")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    problems = _read_back(part)
    if problems:
        part.unlink()
        print("The zip failed its read-back and was deleted:")
        for problem in problems:
            print(f"  {problem}")
        return 1
    os.replace(part, out)
    size = out.stat().st_size / 1e6
    print(f"{len(keep)} files, {size:.1f} MB written to {out}")
    if left:
        print("left out:")
        for pattern, text in EXCLUDE:
            if left.get(pattern):
                print(f"  {left[pattern]} {text}")
    return 0


def main(argv: Optional[list] = None) -> int:
    """Build the share package (see the module text); 0 on success, else 1."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "out", nargs="?",
        help="the zip to write (default: OptiGeoS_share_<date>.zip next to the program folder)",
    )
    args = parser.parse_args(argv)
    out = Path(args.out) if args.out else (
        ROOT.parent / f"OptiGeoS_share_{datetime.date.today().isoformat()}.zip")
    out = out.resolve()
    try:
        tracked, new = list_files(ROOT)
    except FileNotFoundError:
        print("git was not found on PATH (run from Git Bash)")
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"git ls-files failed: {exc.stderr.decode('utf-8', 'replace').strip()}")
        return 1
    new = [p for p in new if not excluded(p)]
    if new:
        print(f"{len(new)} new files are not committed:" if len(new) > 1
              else "1 new file is not committed:")
        for path in new:
            print(f"  {path}")
        print("Commit them (or leave them out in .git/info/exclude) and run again.")
        return 1
    return build(ROOT, out, tracked)


if __name__ == "__main__":
    sys.exit(main())
