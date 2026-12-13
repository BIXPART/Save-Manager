"""Ponto de entrada do Save Manager."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from core import app_paths
from core.game_manager import GameManager
from database.database import Database
from ui.icons import fallback_icon
from ui.main_window import MainWindow
from ui.theme import STYLESHEET


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Save Manager")
    app.setOrganizationName("SaveManager")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    app.setWindowIcon(fallback_icon("Save Manager", 256))

    database = Database(app_paths.database_path())
    try:
        manager = GameManager(database)
    except Exception as exc:  # limite da aplicação
        QMessageBox.critical(
            None,
            "Save Manager",
            f"Não foi possível abrir o banco de dados:\n{exc}",
        )
        return 1

    try:
        manager.ensure_all_local_backup_dirs()
    except Exception as exc:  # a pasta local é importante, mas não impede abrir
        QMessageBox.warning(
            None,
            "Save Manager",
            "Não foi possível preparar as pastas locais de backups:\n"
            f"{exc}",
        )

    window = MainWindow(manager)
    window.show()

    try:
        return app.exec()
    finally:
        database.close()


if __name__ == "__main__":
    sys.exit(main())
