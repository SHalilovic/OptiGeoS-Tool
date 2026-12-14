# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local SQLite persistence used by the OptiGeoS desktop application."""
from .connection import connect, database_path, initialize, transaction

__all__ = ["connect", "database_path", "initialize", "transaction"]
