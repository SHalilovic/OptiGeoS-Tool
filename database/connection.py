# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""SQLite connection and initialization for the local desktop application."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_VERSION = 2
DATA_DIR_ENV = "OPTIGEOS_DATA_DIR"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# raised when the per-user file cannot be opened, read or written (locked, read-only,
# disk full, or a newer schema from a later build)
STORE_ERRORS = (sqlite3.Error, OSError, RuntimeError)

def data_directory() -> Path:
    """Return the writable per-user application-data directory."""
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()

    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "OptiGeoS"


def database_path() -> Path:
    return data_directory() / "optigeos.sqlite"

def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open the SQLite file; no external database server is required."""
    target = Path(path) if path is not None else database_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(target), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def transaction(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    connection = connect(path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize(path: str | Path | None = None) -> Path:
    """Create the database, settings table, and material library on startup."""
    target = Path(path) if path is not None else database_path()
    with transaction(target) as connection:
        current = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema {current} is newer than supported version "
                f"{SCHEMA_VERSION}."
            )
        if current < SCHEMA_VERSION:
            connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            from database.materials_seed import seed

            seed(connection)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return target
