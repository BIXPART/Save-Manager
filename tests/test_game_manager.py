import shutil
import types
import tempfile
import unittest
from pathlib import Path

from core.game_manager import GameManager
from database.database import Database
from database.models import (
    LINUX,
    OPERATION_CONFIG,
    OPERATION_SAVE,
    STATUS_FAILED,
    STATUS_SUCCESS,
    SUPPORTED_OS,
    WINDOWS,
    OSRules,
    RestoreEntry,
)


def _windows_rules() -> OSRules:
    return OSRules(
        save_roots=(r"%APPDATA%\Game",),
        include=("Saves/*.sav",),
        purge=("Saves/cache",),
        restore_map=(
            RestoreEntry(
                "Saves/slot1.sav",
                r"%APPDATA%\Game\Saves\slot1.sav",
            ),
        ),
    )


def _linux_rules() -> OSRules:
    return OSRules(
        save_roots=("~/.local/share/Game",),
        include=("Saves/*.sav",),
        restore_map=(
            RestoreEntry(
                "Saves/slot1.sav",
                "~/.local/share/Game/Saves/slot1.sav",
            ),
        ),
    )


class GameManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.db = Database(self.base / "test.db")
        self.addCleanup(self.db.close)
        self.manager = GameManager(
            self.db,
            icons_dir=self.base / "icons",
            backups_dir=self.base / "backups",
        )

    def test_import_preserves_local_rules_for_os_absent_in_manifest(self) -> None:
        game = self.manager.create_game(
            "Cruzado",
            rules={LINUX: _linux_rules(), WINDOWS: _windows_rules()},
        )
        remote_windows = OSRules(
            save_roots=(r"C:\Users\Steam\Documents\My Games",),
            include=("Saves",),
            purge=("Saves",),
        )
        manifest = types.SimpleNamespace(
            game_id=game.id,
            name="Cruzado",
            rules={WINDOWS: remote_windows},
            retention_limit=12,
            icon=None,
        )
        imported, created = self.manager.import_manifest(manifest)
        self.assertFalse(created)
        self.assertEqual(
            imported.rules_for(LINUX), _linux_rules()
        )
        self.assertEqual(imported.rules_for(WINDOWS), remote_windows)
        self.assertEqual(imported.retention_limit, 12)

    def test_create_game_persists_uuid_and_default_rules(self) -> None:
        game = self.manager.create_game("Meu Jogo")

        self.assertTrue(game.id)
        self.assertEqual(game.name, "Meu Jogo")
        self.assertEqual(set(game.rules), set(SUPPORTED_OS))
        self.assertEqual(game.rules_for(WINDOWS), OSRules())
        self.assertEqual(game.rules_for(LINUX), OSRules())

    def test_create_game_creates_local_backup_folder(self) -> None:
        game = self.manager.create_game("Meu Jogo")

        self.assertIsNotNone(game.local_backup_dir)
        assert game.local_backup_dir is not None
        folder = self.manager.backups_dir / game.local_backup_dir
        self.assertTrue((folder / "saves").is_dir())
        self.assertTrue((folder / "safety").is_dir())
        self.assertIn("Meu Jogo", game.local_backup_dir)
        self.assertIn(game.id[:8], game.local_backup_dir)

    def test_two_games_with_same_name_get_distinct_folders(self) -> None:
        first = self.manager.create_game("Jogo")
        second = self.manager.create_game("Jogo")

        self.assertNotEqual(
            first.local_backup_dir, second.local_backup_dir
        )
        assert first.local_backup_dir is not None
        assert second.local_backup_dir is not None
        self.assertTrue(
            (self.manager.backups_dir / first.local_backup_dir).is_dir()
        )
        self.assertTrue(
            (self.manager.backups_dir / second.local_backup_dir).is_dir()
        )

    def test_rename_keeps_the_local_backup_folder(self) -> None:
        game = self.manager.create_game("Antigo")
        assert game.local_backup_dir is not None
        folder = self.manager.backups_dir / game.local_backup_dir
        (folder / "saves" / "backup_0001.zip").write_bytes(b"zip")

        updated = self.manager.update_game(game.id, name="Novo")

        self.assertEqual(updated.local_backup_dir, game.local_backup_dir)
        self.assertTrue((folder / "saves" / "backup_0001.zip").is_file())

    def test_legacy_game_without_folder_is_repaired(self) -> None:
        game = self.manager.create_game("Legado")
        assert game.local_backup_dir is not None
        old_folder = self.manager.backups_dir / game.local_backup_dir
        shutil.rmtree(old_folder)

        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE games SET local_backup_dir = NULL WHERE id = ?",
                (game.id,),
            )
        legacy = self.manager.get_game(game.id)
        assert legacy is not None
        self.assertIsNone(legacy.local_backup_dir)

        folder = self.manager.ensure_local_backup_dir(legacy)

        self.assertTrue((folder / "saves").is_dir())
        self.assertTrue((folder / "safety").is_dir())
        refreshed = self.manager.get_game(game.id)
        assert refreshed is not None
        self.assertIsNotNone(refreshed.local_backup_dir)

    def test_local_backup_folder_name_is_safe_for_windows(self) -> None:
        game = self.manager.create_game('Jogo: "Teste" / 100%')

        assert game.local_backup_dir is not None
        for forbidden in '<>:"/\\|?*':
            self.assertNotIn(forbidden, game.local_backup_dir)

    def test_rules_roundtrip_and_isolation(self) -> None:
        first = self.manager.create_game(
            "Primeiro",
            rules={WINDOWS: _windows_rules(), LINUX: _linux_rules()},
        )
        second = self.manager.create_game("Segundo")

        loaded = self.manager.get_game(first.id)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.rules_for(WINDOWS), _windows_rules())
        self.assertEqual(loaded.rules_for(LINUX), _linux_rules())
        self.assertEqual(second.rules_for(WINDOWS), OSRules())

    def test_rename_keeps_uuid_and_does_not_touch_other_games(self) -> None:
        first = self.manager.create_game("Antigo")
        second = self.manager.create_game("Outro")

        updated = self.manager.update_game(
            first.id,
            name="Novo",
            rules={WINDOWS: _windows_rules()},
        )

        self.assertEqual(updated.id, first.id)
        self.assertEqual(updated.name, "Novo")
        self.assertEqual(updated.rules_for(WINDOWS), _windows_rules())

        untouched = self.manager.get_game(second.id)
        assert untouched is not None
        self.assertEqual(untouched.name, "Outro")
        self.assertEqual(untouched.rules_for(WINDOWS), OSRules())

    def test_config_change_is_recorded(self) -> None:
        game = self.manager.create_game("Jogo")
        self.manager.update_game(game.id, name="Renomeado")

        operations = [
            row
            for row in self.manager.list_operations(game.id)
            if row["kind"] == OPERATION_CONFIG
        ]
        self.assertEqual(len(operations), 1)
        self.assertEqual(operations[0]["status"], STATUS_SUCCESS)

    def test_operation_history(self) -> None:
        game = self.manager.create_game("Jogo")
        operation_id = self.manager.record_operation(
            game.id, "save", STATUS_SUCCESS, stage="upload"
        )

        rows = self.manager.list_operations(game.id)
        self.assertEqual([row["id"] for row in rows], [operation_id])
        self.assertEqual(rows[0]["stage"], "upload")

    def test_latest_cloud_backup(self) -> None:
        game = self.manager.create_game("Jogo")
        self.assertIsNone(self.manager.latest_cloud_backup(game.id))

        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO version_cache "
                "(game_id, version, filename, size, sha256, "
                "created_at, app_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    game.id,
                    1,
                    "backup_0001.zip",
                    10,
                    "abc",
                    "2026-01-02T03:04:05+00:00",
                    "0.1.0",
                ),
            )

        self.assertEqual(
            self.manager.latest_cloud_backup(game.id),
            "2026-01-02T03:04:05+00:00",
        )

    def test_last_local_record_ignores_failures(self) -> None:
        game = self.manager.create_game("Jogo")
        self.assertIsNone(self.manager.last_local_record(game.id))

        self.manager.record_operation(
            game.id,
            OPERATION_SAVE,
            STATUS_FAILED,
            started_at="2026-01-01T10:00:00+00:00",
            finished_at="2026-01-01T10:01:00+00:00",
        )
        self.assertIsNone(self.manager.last_local_record(game.id))

        self.manager.record_operation(
            game.id,
            OPERATION_SAVE,
            STATUS_SUCCESS,
            started_at="2026-01-02T10:00:00+00:00",
            finished_at="2026-01-02T10:01:00+00:00",
        )
        self.assertEqual(
            self.manager.last_local_record(game.id),
            "2026-01-02T10:01:00+00:00",
        )

    def test_create_with_icon_copies_file(self) -> None:
        source = self.base / "icon.png"
        source.write_bytes(b"\x89PNG\r\n\x1a\n")

        game = self.manager.create_game("Jogo", icon_source=source)
        icon = self.manager.icon_file(game)
        self.assertIsNotNone(icon)
        assert icon is not None
        self.assertTrue(icon.exists())
        self.assertEqual(icon.read_bytes(), source.read_bytes())
        self.assertTrue(icon.name.startswith(game.id))

    def test_set_icon_replaces_previous(self) -> None:
        game = self.manager.create_game("Jogo")
        png = self.base / "a.png"
        ico = self.base / "b.ico"
        png.write_bytes(b"png")
        ico.write_bytes(b"ico")

        first = self.manager.set_icon(game.id, png)
        second = self.manager.set_icon(game.id, ico)

        self.assertNotEqual(first, second)
        self.assertFalse((self.base / "icons" / first).exists())
        self.assertTrue((self.base / "icons" / second).exists())

    def test_rejects_invalid_icon_format(self) -> None:
        source = self.base / "icon.txt"
        source.write_text("não é ícone", encoding="utf-8")

        with self.assertRaises(ValueError):
            self.manager.create_game("Jogo", icon_source=source)

    def test_rejects_empty_name(self) -> None:
        with self.assertRaises(ValueError):
            self.manager.create_game("   ")

    def test_rejects_unsupported_os(self) -> None:
        with self.assertRaises(ValueError):
            self.manager.create_game(
                "Jogo", rules={"macos": OSRules()}
            )

    def test_rejects_relative_save_root(self) -> None:
        with self.assertRaises(ValueError):
            self.manager.create_game(
                "Jogo", rules={WINDOWS: OSRules(save_roots=("Game",))}
            )

    def test_rejects_unsafe_restore_member(self) -> None:
        rules = OSRules(
            save_roots=(r"%APPDATA%\Game",),
            restore_map=(
                RestoreEntry(
                    "../fora.sav", r"%APPDATA%\Game\fora.sav"
                ),
            ),
        )
        with self.assertRaises(ValueError):
            self.manager.create_game("Jogo", rules={WINDOWS: rules})

    def test_rejects_relative_restore_target(self) -> None:
        rules = OSRules(
            save_roots=(r"%APPDATA%\Game",),
            restore_map=(RestoreEntry("Saves/a.sav", "Saves/a.sav"),),
        )
        with self.assertRaises(ValueError):
            self.manager.create_game("Jogo", rules={WINDOWS: rules})

    def test_persists_across_instances(self) -> None:
        game = self.manager.create_game("Jogo")
        self.db.close()

        reopened = Database(self.base / "test.db")
        self.addCleanup(reopened.close)
        manager = GameManager(
            reopened,
            icons_dir=self.base / "icons",
            backups_dir=self.base / "backups",
        )

        loaded = manager.get_game(game.id)
        assert loaded is not None
        self.assertEqual(loaded.name, "Jogo")

    def test_update_requires_some_change(self) -> None:
        game = self.manager.create_game("Jogo")
        with self.assertRaises(ValueError):
            self.manager.update_game(game.id)

    def test_update_missing_game_raises(self) -> None:
        with self.assertRaises(KeyError):
            self.manager.update_game("inexistente", name="X")


if __name__ == "__main__":
    unittest.main()
