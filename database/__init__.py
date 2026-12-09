"""Local SQLite persistence used by the OptiGeoS desktop application."""
from .connection import connect, database_path, initialize, transaction

__all__ = ["connect", "database_path", "initialize", "transaction"]
