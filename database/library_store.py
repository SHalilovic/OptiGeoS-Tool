# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's own library entries (for example grouts) in the per-user SQLite file.

The entries supplied with the program stay in ``data/bhe_database.json``; what a
user saves or imports goes here, so the program folder is never written.  The
table is created when it is first needed (the schema version stays the same, so
older builds can still open the file).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from database.connection import initialize, transaction

_CREATE = """
CREATE TABLE IF NOT EXISTS user_library (
    category    TEXT NOT NULL,
    name        TEXT NOT NULL,
    data_json   TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    PRIMARY KEY (category, name)
)
"""


def _plain(value):
    """Whole numbers as int, so a field shows "1000", not "1000.0"."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _has_table(connection) -> bool:
    row = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'user_library'"
    ).fetchone()
    return row is not None


def load_entries(category: str, path: str | Path | None = None) -> list[dict]:
    """The user's entries of ``category`` as dicts with ``name``, sorted by name.

    Reading never writes: without the table (nothing saved yet) the list is empty.
    """
    initialize(path)
    with transaction(path) as connection:
        if not _has_table(connection):
            return []
        rows = connection.execute(
            "SELECT name, data_json FROM user_library WHERE category = ? "
            "ORDER BY name COLLATE NOCASE",
            (str(category),),
        ).fetchall()
    entries = []
    for row in rows:
        try:
            data = json.loads(row["data_json"])
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        entry = {key: _plain(value) for key, value in data.items() if key != "name"}
        entries.append({"name": row["name"], **entry})
    return entries


def save_entries(category: str, entries, path: str | Path | None = None) -> None:
    """Add or replace ``entries`` (dicts with ``name``) in one transaction.

    A stored entry whose name differs only in case is replaced as well.
    Raises ``ValueError`` for an entry without a name, ``sqlite3.Error`` or
    ``OSError`` when the file cannot be written (nothing is saved then).
    """
    updated_utc = datetime.now(timezone.utc).isoformat()
    rows = {}
    for entry in entries or []:
        name = str((entry or {}).get("name") or "").strip()
        if not name:
            raise ValueError("library entry without a name")
        data = {key: _plain(value) for key, value in entry.items() if key != "name"}
        rows[name.casefold()] = (
            str(category),
            name,
            json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            updated_utc,
        )
    if not rows:
        return
    initialize(path)
    with transaction(path) as connection:
        connection.execute(_CREATE)
        stored = [
            r["name"]
            for r in connection.execute(
                "SELECT name FROM user_library WHERE category = ?", (str(category),)
            ).fetchall()
        ]
        for old in stored:
            new = rows.get(old.casefold())
            if new is not None and new[1] != old:
                connection.execute(
                    "DELETE FROM user_library WHERE category = ? AND name = ?",
                    (str(category), old),
                )
        connection.executemany(
            """
            INSERT INTO user_library(category, name, data_json, updated_utc)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(category, name) DO UPDATE SET
                data_json = excluded.data_json,
                updated_utc = excluded.updated_utc
            """,
            list(rows.values()),
        )


def delete_entry(category: str, name: str, path: str | Path | None = None) -> None:
    """Remove the user's entry ``name`` from ``category``. A supplied entry is not stored here."""
    key = str(name or "").strip().casefold()
    if not key:
        raise ValueError("library entry without a name")
    initialize(path)
    with transaction(path) as connection:
        if not _has_table(connection):
            return
        stored = connection.execute(
            "SELECT name FROM user_library WHERE category = ?", (str(category),)
        ).fetchall()
        for row in stored:
            if str(row["name"]).casefold() == key:
                connection.execute(
                    "DELETE FROM user_library WHERE category = ? AND name = ?",
                    (str(category), row["name"]),
                )
