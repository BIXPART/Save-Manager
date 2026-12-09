"""Camada de persistência local (SQLite)."""

from database.database import Database, DatabaseError, SCHEMA_VERSION

__all__ = ["Database", "DatabaseError", "SCHEMA_VERSION"]
