"""Conexão SQLite e execução de migrações versionadas.

O esquema é versionado por ``PRAGMA user_version``. Cada arquivo em
``database/migrations`` deve começar com o número da versão, por exemplo
``001_initial.sql``. Migrações já aplicadas nunca são reexecutadas.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# Deve acompanhar o maior número de migração existente.
SCHEMA_VERSION = 4


class DatabaseError(RuntimeError):
    """Falha de configuração ou de migração do banco."""


def _migration_version(path: Path) -> int:
    prefix = path.stem.split("_", 1)[0]
    try:
        return int(prefix)
    except ValueError as exc:
        raise DatabaseError(f"Migração com nome inválido: {path.name}") from exc


class Database:
    """Conexão única e migrações do banco local."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    @property
    def connection(self) -> sqlite3.Connection:
        with self._lock:
            if self._connection is None:
                if str(self.path) != ":memory:":
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(
                    str(self.path), timeout=30, check_same_thread=False
                )
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("PRAGMA journal_mode = WAL")
                self._connection = connection
            return self._connection

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    @property
    def schema_version(self) -> int:
        return int(self.connection.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> int:
        """Aplica as migrações pendentes e devolve a versão final."""
        connection = self.connection
        current = self.schema_version
        if current > SCHEMA_VERSION:
            raise DatabaseError(
                f"Banco na versão {current}, mais novo que a suportada "
                f"({SCHEMA_VERSION}). Atualize o aplicativo."
            )

        for version, migration in self._available_migrations():
            if version <= current:
                continue
            script = migration.read_text(encoding="utf-8")
            try:
                connection.executescript(script)
                connection.execute(f"PRAGMA user_version = {version}")
                connection.commit()
            except sqlite3.Error as exc:
                connection.rollback()
                raise DatabaseError(
                    f"Falha ao aplicar a migração {migration.name}: {exc}"
                ) from exc
            current = version

        return current

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Transação com commit no sucesso e rollback em qualquer exceção."""
        with self._lock:
            connection = self.connection
            try:
                yield connection
            except BaseException:
                connection.rollback()
                raise
            else:
                connection.commit()

    @staticmethod
    def _available_migrations() -> list[tuple[int, Path]]:
        if not MIGRATIONS_DIR.is_dir():
            return []
        migrations = [
            (_migration_version(path), path)
            for path in MIGRATIONS_DIR.glob("*.sql")
        ]
        migrations.sort(key=lambda item: item[0])
        versions = [version for version, _ in migrations]
        if len(versions) != len(set(versions)):
            raise DatabaseError("Existem migrações com a mesma versão.")
        return migrations
