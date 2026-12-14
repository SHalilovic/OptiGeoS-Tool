# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the Python review pipeline: black, flake8, pylint, bandit.

Usage (from the project root):

    python -m pip install -r requirements-dev.txt
    python scripts\\code_review.py

It only checks (black --check) and changes no files.  The settings are in
pyproject.toml (black, pylint, bandit) and .flake8.  Without pylint,
``python scripts/lint_subset.py`` checks an agreed subset of its messages.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys

TARGETS = ["main.py", "gui"]

STEPS = [
    ("black", [sys.executable, "-m", "black", "--check", *TARGETS]),
    ("flake8", [sys.executable, "-m", "flake8", *TARGETS]),
    ("pylint", [sys.executable, "-m", "pylint", *TARGETS]),
    # bandit reads [tool.bandit] in pyproject.toml only when it is named with -c
    ("bandit", [sys.executable, "-m", "bandit", "-c", "pyproject.toml", "-r", *TARGETS, "-q"]),
]


def missing_tools() -> list[str]:
    """The checkers of STEPS that are not installed."""
    return [name for name, _command in STEPS if importlib.util.find_spec(name) is None]


def main() -> int:
    missing = missing_tools()
    if missing:
        for name in missing:
            print(f"{name} is not installed: python -m pip install -r requirements-dev.txt")
        if "pylint" in missing:
            print("pylint is not installed: python scripts/lint_subset.py checks a subset")
        return 2
    failed = []
    for name, command in STEPS:
        print(f"\n=== {name} ===")
        result = subprocess.run(command)
        if result.returncode != 0:
            failed.append(name)
            print(f"{name}: FAIL (exit {result.returncode})")
        else:
            print(f"{name}: PASS")
    print("\n=== summary ===")
    if failed:
        print("FAIL:", ", ".join(failed))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
