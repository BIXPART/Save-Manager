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
from ui.game_editor import _relative_to_roots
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
        self.manager = GameManager(
            self.db,
            icons_dir=self.base / "icons",
            backups_dir=self.base / "backups",
        )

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

    def test_new_rules_share_purge_with_include(self) -> None:
        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]

        self.assertFalse(editor.purge_toggle.isChecked())
        self.assertTrue(editor.purge.isHidden())

        editor.include.set_values(("Saves",))

        self.assertEqual(
            dialog.form.rules()[WINDOWS].purge,
            ("Saves",),
        )

    def test_settings_keep_separate_purge(self) -> None:
        rules = {
            WINDOWS: OSRules(
                save_roots=(r"%APPDATA%\Jogo",),
                include=("Saves",),
                purge=("Saves/cache.log",),
            )
        }
        game = self.manager.create_game("Jogo", rules=rules)
        dialog = GameDialog(self.manager, game)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]

        self.assertTrue(editor.purge_toggle.isChecked())
        self.assertFalse(editor.purge.isHidden())
        self.assertEqual(
            dialog.form.rules()[WINDOWS].purge,
            ("Saves/cache.log",),
        )

    def test_settings_keep_empty_purge_from_legacy_game(self) -> None:
        rules = {
            WINDOWS: OSRules(
                save_roots=(r"%APPDATA%\Jogo",),
                include=("Saves",),
                purge=(),
            )
        }
        game = self.manager.create_game("Jogo", rules=rules)
        dialog = GameDialog(self.manager, game)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]

        self.assertTrue(editor.purge_toggle.isChecked())
        self.assertEqual(dialog.form.rules()[WINDOWS].purge, ())

    def test_purge_toggle_copies_include_and_allows_separate(self) -> None:
        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]

        editor.include.set_values(("Saves",))
        editor.purge_toggle.setChecked(True)
        self.assertEqual(editor.purge.values(), ("Saves",))

        editor.purge.set_values(("Saves/cache.log",))
        self.assertEqual(
            dialog.form.rules()[WINDOWS].purge,
            ("Saves/cache.log",),
        )

        editor.purge_toggle.setChecked(False)
        self.assertEqual(
            dialog.form.rules()[WINDOWS].purge,
            ("Saves",),
        )

    def test_all_path_fields_have_picker_buttons(self) -> None:
        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]

        for button in (
            editor.roots.picker_button,
            editor.include.picker_button,
            editor.purge.picker_button,
        ):
            self.assertIsNotNone(button)

    def test_save_root_picker_adds_directory(self) -> None:
        root = self.base / "root"
        root.mkdir()

        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]

        with patch(
            "ui.game_editor.QFileDialog.getExistingDirectory",
            return_value=str(root),
        ):
            editor.roots._choose_folder()

        self.assertEqual(editor.roots.values(), (str(root),))

    def test_include_picker_adds_path_relative_to_root(self) -> None:
        root = self.base / "root"
        source = root / "Saves" / "slot1.sav"
        source.parent.mkdir(parents=True)
        source.write_text("dados", encoding="utf-8")

        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]
        editor.roots.set_values((str(root),))

        with patch(
            "ui.game_editor.QFileDialog.getOpenFileName",
            return_value=(str(source), ""),
        ):
            editor.include._choose_file()

        self.assertEqual(editor.include.values(), ("Saves/slot1.sav",))

    def test_no_restore_map_section_and_legacy_map_preserved(self) -> None:
        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        editor = dialog.form._editors[WINDOWS]
        self.assertFalse(hasattr(editor, "restore_map"))

        legacy = (
            RestoreEntry("Saves/a.sav", str(self.base / "Saves" / "a.sav")),
        )
        game = self.manager.create_game(
            "Legado",
            rules={
                WINDOWS: OSRules(
                    save_roots=(str(self.base),),
                    include=("Saves",),
                    restore_map=legacy,
                )
            },
        )
        legacy_dialog = GameDialog(self.manager, game)
        self.addCleanup(legacy_dialog.deleteLater)
        self.assertEqual(
            legacy_dialog.form.rules()[WINDOWS].restore_map, legacy
        )

    def test_dialog_opens_on_current_os_tab(self) -> None:
        from core.platform_utils import current_os_name

        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        current = current_os_name()
        self.assertIs(
            dialog.form.tabs.currentWidget(),
            dialog.form._editors[current],
        )

    def test_retention_slider_range_and_value(self) -> None:
        dialog = GameDialog(self.manager)
        self.addCleanup(dialog.deleteLater)
        form = dialog.form
        self.assertEqual(form.retention_slider.minimum(), 5)
        self.assertEqual(form.retention_slider.maximum(), 20)
        self.assertEqual(form.retention_limit(), 10)
        form.retention_spin.setValue(7)
        self.assertEqual(form.retention_slider.value(), 7)
        self.assertEqual(form.retention_limit(), 7)

    def test_relative_to_roots_uses_deepest_root(self) -> None:
        root = self.base / "root"
        nested = root / "Saves"
        file = nested / "slot1.sav"
        file.parent.mkdir(parents=True)
        file.write_text("dados", encoding="utf-8")

        self.assertEqual(
            _relative_to_roots(file, (str(root),)),
            "Saves/slot1.sav",
        )
        self.assertEqual(
            _relative_to_roots(file, (str(root), str(nested))),
            "slot1.sav",
        )
        with self.assertRaises(ValueError):
            _relative_to_roots(file, ())
        with self.assertRaises(ValueError):
            _relative_to_roots(root, (str(root),))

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

    def test_saving_unchanged_legacy_purge_is_noop(self) -> None:
        rules = {
            WINDOWS: OSRules(
                save_roots=(r"%APPDATA%\Jogo",),
                include=("Saves",),
                purge=(),
            )
        }
        game = self.manager.create_game("Jogo", rules=rules)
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
