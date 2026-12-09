"""Janela principal do Save Manager."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.game_manager import GameManager
from database.models import Game
from ui.game_settings import GameDialog
from ui.game_tray import GameTray
from ui.icons import load_game_icon


def _format_timestamp(value: str | None) -> str:
    if not value:
        return "—"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%d/%m/%Y %H:%M")


class MainWindow(QMainWindow):
    """Tela principal: bandeja de jogos, datas e botões SAVE/LOAD."""

    def __init__(self, manager: GameManager) -> None:
        super().__init__()
        self.manager = manager
        self.current_game_id: str | None = None

        self.setWindowTitle("Save Manager")
        self.resize(760, 620)
        self.setMinimumSize(560, 480)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.tray = GameTray(manager.icons_dir, self)
        self.tray.game_selected.connect(self.select_game)
        self.tray.add_game_requested.connect(self.open_add_dialog)
        self.tray.settings_requested.connect(self.open_settings)
        root.addWidget(self.tray)

        content = QWidget(self)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(32, 24, 32, 30)
        content_layout.setSpacing(10)
        root.addWidget(content, 1)

        self.icon_label = QLabel(self)
        self.icon_label.setFixedSize(112, 112)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content_layout.addWidget(
            self.icon_label, 0, Qt.AlignmentFlag.AlignHCenter
        )

        self.name_label = QLabel(self)
        self.name_label.setObjectName("GameName")
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label.setWordWrap(True)
        content_layout.addWidget(self.name_label)

        self.hint_label = QLabel(self)
        self.hint_label.setObjectName("EmptyHint")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setWordWrap(True)
        content_layout.addWidget(self.hint_label)

        dates = QHBoxLayout()
        dates.setSpacing(48)
        dates.addStretch(1)
        self.cloud_box, self.cloud_value = self._date_block(
            "Último backup na nuvem"
        )
        self.local_box, self.local_value = self._date_block(
            "Último registro local"
        )
        dates.addWidget(self.cloud_box)
        dates.addWidget(self.local_box)
        dates.addStretch(1)
        content_layout.addLayout(dates)

        content_layout.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(24)
        actions.addStretch(1)
        self.save_button = QPushButton("SAVE", self)
        self.save_button.setObjectName("SaveButton")
        self.save_button.setMinimumSize(200, 64)
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.load_button = QPushButton("LOAD", self)
        self.load_button.setObjectName("LoadButton")
        self.load_button.setMinimumSize(200, 64)
        self.load_button.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(self.save_button)
        actions.addWidget(self.load_button)
        actions.addStretch(1)
        content_layout.addLayout(actions)

        self.save_button.clicked.connect(self._on_save)
        self.load_button.clicked.connect(self._on_load)

        self.refresh_games()

    # -- dados ----------------------------------------------------------

    def refresh_games(self, preferred_id: str | None = None) -> None:
        games = self.manager.list_games()
        ids = {game.id for game in games}

        if preferred_id is not None and preferred_id in ids:
            self.current_game_id = preferred_id
        elif self.current_game_id not in ids:
            self.current_game_id = games[0].id if games else None

        self.tray.set_games(games, self.current_game_id)
        self._update_content()

    def select_game(self, game_id: str) -> None:
        if self.manager.get_game(game_id) is None:
            return
        self.current_game_id = game_id
        self.tray.set_selected(game_id)
        self._update_content()

    # -- diálogos --------------------------------------------------------

    def open_add_dialog(self) -> None:
        dialog = GameDialog(self.manager, None, self)
        if (
            dialog.exec() == QDialog.DialogCode.Accepted
            and dialog.result_game is not None
        ):
            self.refresh_games(dialog.result_game.id)

    def open_settings(self, game_id: str) -> None:
        game = self.manager.get_game(game_id)
        if game is None:
            return
        dialog = GameDialog(self.manager, game, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_games(game_id)

    # -- ações ainda pendentes ------------------------------------------

    def _on_save(self) -> None:
        QMessageBox.information(
            self,
            "SAVE",
            "A operação SAVE ainda não está disponível nesta versão.\n"
            "Nenhum arquivo foi alterado.",
        )

    def _on_load(self) -> None:
        QMessageBox.information(
            self,
            "LOAD",
            "A operação LOAD ainda não está disponível nesta versão.\n"
            "Nenhum arquivo foi alterado.",
        )

    # -- montagem --------------------------------------------------------

    def _date_block(self, caption: str) -> tuple[QWidget, QLabel]:
        box = QWidget(self)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        caption_label = QLabel(caption, box)
        caption_label.setObjectName("DateCaption")
        caption_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        value_label = QLabel("—", box)
        value_label.setObjectName("DateValue")
        value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(caption_label)
        layout.addWidget(value_label)
        return box, value_label

    def _update_content(self) -> None:
        game = (
            self.manager.get_game(self.current_game_id)
            if self.current_game_id
            else None
        )

        if game is None:
            self.current_game_id = None
            self.setWindowTitle("Save Manager")
            self.name_label.setText("Nenhum jogo cadastrado")
            self.hint_label.setText(
                "Use o botão + na bandeja superior para adicionar um jogo."
            )
            self.hint_label.show()
            self.icon_label.hide()
            self.cloud_box.hide()
            self.local_box.hide()
            self.save_button.setEnabled(False)
            self.load_button.setEnabled(False)
            return

        self._display_game(game)

    def _display_game(self, game: Game) -> None:
        self.setWindowTitle(f"Save Manager — {game.name}")
        icon = load_game_icon(game, self.manager.icons_dir)
        self.icon_label.setPixmap(icon.pixmap(112, 112))
        self.icon_label.show()

        self.name_label.setText(game.name)
        self.hint_label.hide()
        self.cloud_value.setText(
            _format_timestamp(self.manager.latest_cloud_backup(game.id))
        )
        self.local_value.setText(
            _format_timestamp(self.manager.last_local_record(game.id))
        )
        self.cloud_box.show()
        self.local_box.show()
        self.save_button.setEnabled(True)
        self.load_button.setEnabled(True)
