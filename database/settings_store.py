# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistence operations for the SQLite ``settings`` table."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .connection import transaction  

def load_all(path: str | Path | None = None) -> dict[str, Any]:

    values: dict[str, Any] = {}
    with transaction(path) as connection:
        rows = connection.execute(
            "SELECT key, value_json FROM settings ORDER BY key"
        ).fetchall()
    for row in rows:
        try:
            values[row["key"]] = json.loads(row["value_json"])
        except (TypeError, json.JSONDecodeError):
            continue
    return values


def save_many(values: dict[str, Any], path: str | Path | None = None) -> None:
    if not values:  # Safety check: if dictionary is empty, do nothing
        return
        
    updated_utc = datetime.now(timezone.utc).isoformat()
    rows = [
        (
            str(key),
            json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            updated_utc,
        )
        for key, value in values.items()
    ]
    with transaction(path) as connection:
        connection.executemany(
            """
            INSERT INTO settings(key, value_json, updated_utc)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_utc = excluded.updated_utc
            """,
            rows,
        )
