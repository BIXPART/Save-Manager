import dataclasses
import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from cloud.google_drive import DriveRepository
from cloud.manifest import (
    GameManifest,
    IconPayload,
    IndexDocument,
    VersionInfo,
    backup_name,
)
from core.backup_manager import BackupManager
from core.cloud_service import CloudService
from core.errors import (
    ManifestError,
    OperationError,
)
from core.file_manager import resolve_purge_paths, validate_zip
from core.game_manager import GameManager
from core.platform_utils import current_os_name
from core.restore_manager import RestoreManager, build_load_plan
from core.path_safety import PathSecurityError
from database.database import Database
from database.models import OSRules, RestoreEntry
from tests.support import FakeDriveClient


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "game"
        self.saves = self.root / "Saves"
        self.saves.mkdir(parents=True)
        self.slot1 = self.saves / "slot1.sav"
        self.slot2 = self.saves / "slot2.sav"
        self.cache = self.saves / "cache.log"
        self.slot1.write_text("um", encoding="utf-8")
        self.slot2.write_text("dois", encoding="utf-8")
        self.cache.write_text("cache", encoding="utf-8")

        self.db = Database(self.base / "db.sqlite")
        self.addCleanup(self.db.close)
        self.gm = GameManager(
            self.db,
            icons_dir=self.base / "icons",
            backups_dir=self.base / "backups",
        )
        self.drive = FakeDriveClient()
        self.repository = DriveRepository(
            self.drive, temp_dir=self.base / "temp"
        )
        self.cloud = CloudService(self.gm, self.repository)
        self.rules = OSRules(
            save_roots=(str(self.root),),
            include=("Saves/slot1.sav", "Saves/slot2.sav"),
            purge=("Saves/cache.log",),
            restore_map=(
                RestoreEntry("Saves/slot1.sav", str(self.slot1)),
                RestoreEntry("Saves/slot2.sav", str(self.slot2)),
            ),
        )
        self.game = self.gm.create_game(
            "Jogo", rules={current_os_name(): self.rules}
        )
        self.backup = BackupManager(
            self.gm,
            self.cloud,
            temp_root=self.base / "temp",
            locks_dir=self.base / "locks",
        )
        self.restore = RestoreManager(
            self.gm,
            self.cloud,
            temp_root=self.base / "temp",
            locks_dir=self.base / "locks",
        )

    def versions(self):
        return self.cloud.list_versions(self.game)

    def latest(self):
        return self.versions()[-1]


class SaveTests(_Base):
    def test_save_creates_zip_index_game_json_and_cache(self) -> None:
        result = self.backup.save(self.game)

        self.assertEqual(result.version.version, 1)
        self.assertEqual(result.version.filename, "backup_0001.zip")
        self.assertEqual(len(self.drive.backup_items()), 1)
        self.assertIsNotNone(self.drive.find_child("root", "SaveManager"))
        self.assertIsNotNone(self.drive.by_name("game.json"))
        self.assertIsNotNone(self.drive.by_name("index.json"))
        self.assertIsNotNone(self.gm.latest_cloud_backup(self.game.id))

        versions = self.versions()
        self.assertEqual([v.version for v in versions], [1])
        self.assertEqual(versions[0].sha256, result.version.sha256)

        local = self.gm.local_saves_dir(self.game) / "backup_0001.zip"
        self.assertTrue(local.is_file())
        self.assertEqual(local.stat().st_size, result.version.size)
        self.assertEqual(
            hashlib.sha256(local.read_bytes()).hexdigest(),
            result.version.sha256,
        )

    def test_save_fails_without_files(self) -> None:
        self.slot1.unlink()
        self.slot2.unlink()

        with self.assertRaises(OperationError):
            self.backup.save(self.game)
        self.assertEqual(self.drive.backup_items(), [])

    def test_save_fails_without_include(self) -> None:
        game = self.gm.create_game(
            "Vazio",
            rules={current_os_name(): OSRules(save_roots=(str(self.root),))},
        )
        with self.assertRaises(OperationError):
            self.backup.save(game)

    def test_upload_failure_preserves_previous_backup(self) -> None:
        self.backup.save(self.game)
        before = self.drive.by_name("index.json").data

        self.drive.fail_upload = True
        with self.assertRaises(OperationError):
            self.backup.save(self.game)
        self.drive.fail_upload = False

        self.assertEqual(len(self.drive.backup_items()), 1)
        self.assertEqual(self.drive.by_name("index.json").data, before)
        operations = self.gm.list_operations(self.game.id)
        self.assertEqual(operations[-1]["status"], "failed")
        local_names = sorted(
            path.name
            for path in self.gm.local_saves_dir(self.game).glob(
                "backup_*.zip"
            )
        )
        self.assertEqual(local_names, ["backup_0001.zip"])

    def test_save_succeeds_with_warning_if_local_copy_fails(self) -> None:
        with patch(
            "core.backup_manager.store_local_backup",
            side_effect=OSError("disco local cheio"),
        ):
            result = self.backup.save(self.game)

        self.assertEqual(len(self.drive.backup_items()), 1)
        self.assertTrue(result.warnings)
        self.assertIn("pasta local", result.warnings[0])

    def test_save_refuses_local_folder_inside_save_root(self) -> None:
        self.gm.backups_dir = self.root / "backups"

        with self.assertRaises(OperationError) as context:
            self.backup.save(self.game)

        self.assertIn("dentro de um save_root", str(context.exception))
        self.assertEqual(self.drive.backup_items(), [])

    def test_orphan_backup_is_reconstructed_from_recovery(self) -> None:
        self.backup.save(self.game)
        recovery = self.drive.by_name("Recovery")
        data = self.drive.by_name("backup_0001.zip").data
        self.drive.upload_bytes(
            data,
            recovery.id,
            "backup_0002.zip",
            "application/zip",
            {"sha256": hashlib.sha256(data).hexdigest(), "version": "2"},
        )

        versions = self.versions()
        self.assertEqual([version.version for version in versions], [1, 2])

    def test_retention_keeps_ten_and_never_renumbers(self) -> None:
        for _index in range(12):
            self.backup.save(self.game)

        names = sorted(item.name for item in self.drive.backup_items())
        self.assertEqual(len(names), 10)
        self.assertEqual(names[0], backup_name(3))
        self.assertEqual(names[-1], backup_name(12))
        versions = self.versions()
        self.assertEqual([v.version for v in versions], list(range(3, 13)))
        local_names = sorted(
            path.name
            for path in self.gm.local_saves_dir(self.game).glob(
                "backup_*.zip"
            )
        )
        self.assertEqual(local_names, names)


class LoadTests(_Base):
    def _obtain_version(self) -> VersionInfo:
        self.backup.save(self.game)
        return self.latest()

    def test_load_restores_files_and_deletes_purge(self) -> None:
        version = self._obtain_version()
        self.slot1.write_text("alterado", encoding="utf-8")
        self.slot2.write_text("alterado", encoding="utf-8")

        result = self.restore.load(self.game, version)

        self.assertEqual(self.slot1.read_text(encoding="utf-8"), "um")
        self.assertEqual(self.slot2.read_text(encoding="utf-8"), "dois")
        self.assertFalse(self.cache.exists())
        self.assertTrue(result.snapshot_path.is_dir())
        self.assertEqual(
            result.snapshot_path.parent,
            self.gm.local_safety_dir(self.game),
        )
        self.assertEqual(result.files_restored, 2)
        self.assertIsNotNone(self.gm.last_local_record(self.game.id))

    def test_purge_accepts_include_patterns(self) -> None:
        rules = OSRules(
            save_roots=(str(self.root),),
            purge=("Saves/*.sav",),
        )

        _roots, files, directories = resolve_purge_paths(rules)

        self.assertEqual(
            {path.name for path in files}, {"slot1.sav", "slot2.sav"}
        )
        self.assertEqual(directories, [])

    def test_purge_never_adds_save_root_itself(self) -> None:
        rules = OSRules(
            save_roots=(str(self.root),),
            purge=("**",),
        )

        _roots, _files, directories = resolve_purge_paths(rules)

        self.assertNotIn(self.root, directories)
        self.assertIn(self.saves, directories)

    def test_corrupted_download_does_not_touch_local_files(self) -> None:
        version = self._obtain_version()
        self.slot1.write_text("alterado", encoding="utf-8")
        stored = self.drive.by_name(version.filename)
        stored.data = b"isto nao e um zip"

        with self.assertRaises(OperationError):
            self.restore.load(self.game, version)

        self.assertEqual(self.slot1.read_text(encoding="utf-8"), "alterado")
        self.assertTrue(self.cache.exists())

    def test_load_refuses_safety_folder_inside_save_root(self) -> None:
        version = self._obtain_version()
        self.slot1.write_text("alterado", encoding="utf-8")
        self.gm.backups_dir = self.root / "backups"

        with self.assertRaises(OperationError) as context:
            self.restore.load(self.game, version)

        self.assertIn("dentro de um save_root", str(context.exception))
        self.assertEqual(self.slot1.read_text(encoding="utf-8"), "alterado")
        self.assertTrue(self.cache.exists())

    def test_failure_during_restore_rolls_back(self) -> None:
        version = self._obtain_version()
        self.slot1.write_text("antes-1", encoding="utf-8")
        self.slot2.write_text("antes-2", encoding="utf-8")
        self.cache.write_text("antes-cache", encoding="utf-8")

        real_extract = __import__(
            "core.file_manager", fromlist=["extract_member"]
        ).extract_member
        calls = {"count": 0}

        def failing_extract(archive, member, destination):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("falha simulada no meio da restauração")
            return real_extract(archive, member, destination)

        with patch(
            "core.restore_manager.extract_member",
            side_effect=failing_extract,
        ):
            with self.assertRaises(OperationError) as context:
                self.restore.load(self.game, version)

        self.assertIs(context.exception.rolled_back, True)
        self.assertEqual(self.slot1.read_text(encoding="utf-8"), "antes-1")
        self.assertEqual(self.slot2.read_text(encoding="utf-8"), "antes-2")
        self.assertEqual(
            self.cache.read_text(encoding="utf-8"), "antes-cache"
        )

    def test_load_restores_automatically_without_restore_map(self) -> None:
        rules = OSRules(
            save_roots=(str(self.root),),
            include=("Saves/slot1.sav", "Saves/slot2.sav"),
            purge=("Saves/cache.log",),
        )
        game = self.gm.create_game(
            "Automático", rules={current_os_name(): rules}
        )
        self.backup.save(game)
        version = self.cloud.list_versions(game)[-1]
        self.assertEqual(
            set(version.members),
            {"Saves/slot1.sav", "Saves/slot2.sav"},
        )

        self.slot1.write_text("alterado", encoding="utf-8")
        self.slot2.unlink()
        self.cache.write_text("cache-novo", encoding="utf-8")

        result = self.restore.load(game, version)
        self.assertEqual(result.files_restored, 2)
        self.assertEqual(result.files_deleted, 1)
        self.assertEqual(self.slot1.read_text(encoding="utf-8"), "um")
        self.assertEqual(self.slot2.read_text(encoding="utf-8"), "dois")
        self.assertFalse(self.cache.exists())

    def test_retention_keeps_only_game_limit(self) -> None:
        game = self.gm.create_game(
            "Retenção",
            rules={current_os_name(): self.rules},
            retention_limit=5,
        )
        for _ in range(6):
            self.backup.save(game)
        versions = self.cloud.list_versions(game)
        self.assertEqual([v.version for v in versions], [2, 3, 4, 5, 6])
        local = sorted(
            path.name
            for path in self.gm.local_saves_dir(game).glob("backup_*.zip")
        )
        self.assertEqual(
            local,
            [f"backup_{i:04d}.zip" for i in range(2, 7)],
        )

    def test_plan_rejects_target_outside_save_root(self) -> None:
        outside = self.base / "fora.sav"
        rules = OSRules(
            save_roots=(str(self.root),),
            restore_map=(RestoreEntry("Saves/slot1.sav", str(outside)),),
        )
        game = self.gm.create_game(
            "Fora", rules={current_os_name(): rules}
        )
        self.backup.save(self.game)
        # Versão antiga, sem a lista de membros: vale o destino explícito.
        version = dataclasses.replace(self.latest(), members=())

        with self.assertRaises(PathSecurityError):
            build_load_plan(game, version)


class ZipSafetyTests(unittest.TestCase):
    def test_rejects_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "malicioso.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("../fora.sav", "x")
            with self.assertRaises(OperationError):
                validate_zip(path)

    def test_rejects_symlink_member(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "link.zip"
            info = zipfile.ZipInfo("link")
            info.external_attr = (0o120777 << 16)
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(info, "destino")
            with self.assertRaises(OperationError):
                validate_zip(path)


class ManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_game_manifest_roundtrip_and_import(self) -> None:
        base = self.base
        db = Database(base / "db.sqlite")
        self.addCleanup(db.close)
        manager = GameManager(
            db,
            icons_dir=base / "icons",
            backups_dir=base / "backups",
        )
        icon = base / "icon.png"
        icon.write_bytes(b"png-data")
        game = manager.create_game(
            "Portátil",
            rules={
                current_os_name(): OSRules(
                    save_roots=(str(base / "root"),),
                    include=("Saves",),
                )
            },
            icon_source=icon,
        )
        icon_path = manager.icon_file(game)
        assert icon_path is not None
        manifest = GameManifest(
            game_id=game.id,
            name=game.name,
            rules=game.rules,
            updated_at=game.updated_at,
            icon=IconPayload(icon_path.name, icon_path.read_bytes()),
        )

        parsed = GameManifest.from_json(manifest.to_json())
        self.assertEqual(parsed.to_dict(), manifest.to_dict())

        other_db = Database(base / "other.sqlite")
        self.addCleanup(other_db.close)
        other = GameManager(
            other_db,
            icons_dir=base / "other-icons",
            backups_dir=base / "other-backups",
        )
        imported, created = other.import_manifest(parsed)
        self.assertTrue(created)
        self.assertEqual(imported.id, game.id)
        self.assertEqual(imported.name, "Portátil")
        self.assertEqual(
            imported.rules_for(current_os_name()),
            game.rules_for(current_os_name()),
        )
        imported_icon = other.icon_file(imported)
        assert imported_icon is not None
        self.assertEqual(imported_icon.read_bytes(), b"png-data")
        self.assertIsNotNone(imported.local_backup_dir)
        assert imported.local_backup_dir is not None
        imported_folder = other.backups_dir / imported.local_backup_dir
        self.assertTrue((imported_folder / "saves").is_dir())
        self.assertTrue((imported_folder / "safety").is_dir())

    def test_index_roundtrip_and_validation(self) -> None:
        version = VersionInfo(
            version=1,
            filename=backup_name(1),
            size=10,
            sha256="a" * 64,
            created_at="2026-01-01T00:00:00+00:00",
            app_version="0.1.0",
            members=("Saves/slot1.sav", "Saves/slot2.sav"),
        )
        document = IndexDocument(
            game_id="jogo",
            versions=(version,),
            updated_at="2026-01-01T00:00:00+00:00",
        )
        self.assertEqual(
            IndexDocument.from_json(document.to_json()).to_dict(),
            document.to_dict(),
        )

        invalid = document.to_dict()
        invalid["versions"][0]["sha256"] = "curto"
        with self.assertRaises(ManifestError):
            IndexDocument.from_dict(invalid)


if __name__ == "__main__":
    unittest.main()
