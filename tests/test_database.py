import sqlite3
import tempfile
import unittest
from pathlib import Path

from database.database import SCHEMA_VERSION, Database, DatabaseError


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "test.db")
        self.addCleanup(self.db.close)

    def test_migrate_creates_expected_schema(self) -> None:
        self.assertEqual(self.db.migrate(), SCHEMA_VERSION)

        tables = {
            row["name"]
            for row in self.db.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        self.assertTrue(
            {
                "games",
                "game_os_rules",
                "operations",
                "version_cache",
                "snapshots",
            }.issubset(tables)
        )
        self.assertEqual(self.db.schema_version, SCHEMA_VERSION)
        columns = {
            row["name"]
            for row in self.db.connection.execute(
                "PRAGMA table_info(games)"
            )
        }
        self.assertIn("local_backup_dir", columns)

    def test_migrate_is_idempotent(self) -> None:
        self.db.migrate()
        self.assertEqual(self.db.migrate(), SCHEMA_VERSION)

    def test_newer_schema_is_rejected(self) -> None:
        self.db.connection.execute(
            f"PRAGMA user_version = {SCHEMA_VERSION + 1}"
        )
        with self.assertRaises(DatabaseError):
            self.db.migrate()

    def test_foreign_keys_are_enforced(self) -> None:
        self.db.migrate()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as connection:
                connection.execute(
                    "INSERT INTO game_os_rules (game_id, os_name) "
                    "VALUES ('inexistente', 'windows')"
                )

    def test_transaction_rolls_back_on_error(self) -> None:
        self.db.migrate()
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as connection:
                connection.execute(
                    "INSERT INTO games "
                    "(id, name, created_at, updated_at) "
                    "VALUES ('id', 'Jogo', 'agora', 'agora')"
                )
                raise RuntimeError("falha simulada")

        count = self.db.connection.execute(
            "SELECT COUNT(*) FROM games"
        ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_transaction_commits_on_success(self) -> None:
        self.db.migrate()
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO games "
                "(id, name, created_at, updated_at) "
                "VALUES ('id', 'Jogo', 'agora', 'agora')"
            )

        count = self.db.connection.execute(
            "SELECT COUNT(*) FROM games"
        ).fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
