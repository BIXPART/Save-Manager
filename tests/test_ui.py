import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from cloud.google_drive import DriveRepository
from core.cloud_service import CloudService
from core.game_manager import GameManager
from database.database import Database
from database.models import WINDOWS, OSRules, RestoreEntry
from core.platform_utils import current_os_name
from ui.game_settings import GameDialog
from ui.icons import load_game_icon
from ui.main_window import MainWindow
from ui.services import ServiceBundle
from tests.support import FakeDriveClient

_APP: QApplication | None = None


def setUpModule() -> None:  # noqa: N802 (padrão do unittest)
    global _APP
    _APP = QApplication.instance() or QApplication([])


class UITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.db = Database(self.base / "ui.db")
        self.addCleanup(self.db.close)
        self.manager = GameManager(self.db, icons_dir=self.base / "icons")

    def window(self) -> MainWindow:
        window = MainWindow(self.manager)
        self.addCleanup(window.deleteLater)
        return window

    def window_with_drive(self, drive: FakeDriveClient) -> MainWindow:
        cloud = CloudService(
            self.manager,
            DriveRepository(drive, temp_dir=self.base / "temp"),
        )
        services = ServiceBundle(
            self.manager,
            cloud_factory=lambda: cloud,
            temp_root=self.base / "temp",
            snapshots_root=self.base / "snapshots",
            locks_dir=self.base / "locks",
        )
        window = MainWindow(self.manager, services=services)
        self.addCleanup(window.deleteLater)
        return window

    def test_empty_state_disables_actions(self) -> None:
        window = self.window()

        self.assertFalse(window.save_button.isEnabled())
        self.assertFalse(window.load_button.isEnabled())
        self.assertEqual(window.name_label.text(), "Nenhum jogo cadastrado")
        self.assertFalse(window.tray.add_button.isHidden())

    def test_selected_game_is_displayed(self) -> None:
        game = self.manager.create_game("Baldur's Gate 3")
        window = self.window()

        self.assertEqual(window.current_game_id, game.id)
        self.assertEqual(window.name_label.text(), "Baldur's Gate 3")
        self.assertTrue(window.save_button.isEnabled())
        self.assertTrue(window.load_button.isEnabled())
        self.assertEqual(window.cloud_value.text(), "—")
        self.assertEqual(window.local_value.text(), "—")

    def test_tray_collapses_to_selected_game(self) -> None:
        first = self.manager.create_game("Aaa")
        second = self.manager.create_game("Bbb")
        window = self.window()

        window.tray.set_expanded(False)
        self.assertTrue(window.tray.game_button(second.id).isHidden())
        self.assertFalse(window.tray.game_button(first.id).isHidden())

        window.tray.set_expanded(True)
        self.assertFalse(window.tray.game_button(second.id).isHidden())

    def test_clicking_game_selects_it(self) -> None:
        first = self.manager.create_game("Aaa")
        second = self.manager.create_game("Bbb")
        window = self.window()
        window.tray.set_expanded(True)

        window.tray.game_button(second.id).click()

        self.assertEqual(window.current_game_id, second.id)
        self.assertEqual(window.name_label.text(), "Bbb")
        self.assertNotEqual(first.id, second.id)

    def test_add_dialog_creates_game(self) -> None:
        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)

        dialog.form.name_edit.setText("Novo Jogo")
        dialog._save()

        self.assertEqual(dialog.result(), 1)
        self.assertEqual(
            [game.name for game in self.manager.list_games()],
            ["Novo Jogo"],
        )

    def test_settings_dialog_prefills_and_updates(self) -> None:
        rules = {
            WINDOWS: OSRules(
                save_roots=(r"%APPDATA%\Jogo",),
                include=("Saves",),
                restore_map=(
                    RestoreEntry(
                        "Saves/a.sav",
                        r"%APPDATA%\Jogo\Saves\a.sav",
                    ),
                ),
            )
        }
        game = self.manager.create_game("Antigo", rules=rules)
        dialog = GameDialog(self.manager, game)
        self.addCleanup(dialog.deleteLater)

        self.assertEqual(dialog.form.name_edit.text(), "Antigo")
        self.assertEqual(
            dialog.form.rules()[WINDOWS].save_roots,
            (r"%APPDATA%\Jogo",),
        )
        self.assertEqual(
            dialog.form.rules()[WINDOWS].restore_map,
            rules[WINDOWS].restore_map,
        )

        dialog.form.name_edit.setText("Novo")
        dialog._save()

        updated = self.manager.get_game(game.id)
        assert updated is not None
        self.assertEqual(updated.name, "Novo")
        self.assertEqual(updated.id, game.id)

    def test_saving_unchanged_settings_is_noop(self) -> None:
        game = self.manager.create_game("Jogo")
        before = len(self.manager.list_operations(game.id))

        dialog = GameDialog(self.manager, game)
        self.addCleanup(dialog.deleteLater)
        dialog._save()

        self.assertEqual(dialog.result(), 1)
        self.assertEqual(
            len(self.manager.list_operations(game.id)), before
        )

    def test_save_button_runs_real_save(self) -> None:
        root = self.base / "jogo"
        saves = root / "Saves"
        saves.mkdir(parents=True)
        (saves / "slot.sav").write_text("dados", encoding="utf-8")
        self.manager.create_game(
            "Jogo",
            rules={
                current_os_name(): OSRules(
                    save_roots=(str(root),),
                    include=("Saves/slot.sav",),
                )
            },
        )
        drive = FakeDriveClient()
        window = self.window_with_drive(drive)

        with patch("ui.main_window.QMessageBox.information") as info:
            window.save_button.click()
            _APP.processEvents()

        self.assertEqual(len(drive.backup_items()), 1)
        self.assertTrue(info.called)
        self.assertNotEqual(window.cloud_value.text(), "—")

    def test_fallback_icon_is_generated(self) -> None:
        game = self.manager.create_game("Jogo")
        icon = load_game_icon(game, self.manager.icons_dir)
        self.assertFalse(icon.isNull())


if __name__ == "__main__":
    unittest.main()
