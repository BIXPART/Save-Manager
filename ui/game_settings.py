"""Janela de cadastro e configurações individuais de um jogo."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from core.game_manager import GameManager
from database.models import Game, OSRules
from ui.game_editor import GameForm


class GameDialog(QDialog):
    """Adiciona um jogo novo ou edita um existente."""

    def __init__(
        self,
        manager: GameManager,
        game: Game | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager
        self.game = game
        self.result_game: Game | None = None

        if game is None:
            self.setWindowTitle("Adicionar jogo")
        else:
            self.setWindowTitle(f"Configurações — {game.name}")

        self.setModal(True)
        self.resize(800, 680)

        layout = QVBoxLayout(self)

        icon_path = manager.icon_file(game) if game is not None else None
        self.form = GameForm(
            rules_by_os=dict(game.rules) if game is not None else {},
            name=game.name if game is not None else "",
            icon_path=icon_path,
            parent=self,
            retention_limit=(
                game.retention_limit if game is not None else 10
            ),
        )
        layout.addWidget(self.form, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_button = buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        )
        if save_button is not None:
            save_button.setText("Salvar")
        if cancel_button is not None:
            cancel_button.setText("Cancelar")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        try:
            rules = self.form.rules()
            icon = self.form.icon_source()

            if self.game is None:
                game = self.manager.create_game(
                    self.form.game_name(),
                    rules,
                    icon,
                    retention_limit=self.form.retention_limit(),
                )
            else:
                if self._is_unchanged(rules, icon):
                    self.accept()
                    return
                game = self.manager.update_game(
                    self.game.id,
                    name=self.form.game_name(),
                    rules=rules,
                    icon_source=icon,
                    retention_limit=self.form.retention_limit(),
                )
        except Exception as exc:  # limite da interface
            QMessageBox.critical(
                self, "Não foi possível salvar", str(exc)
            )
            return

        self.result_game = game
        self.accept()

    def _is_unchanged(
        self, rules: dict[str, OSRules], icon: object
    ) -> bool:
        if icon is not None or self.game is None:
            return False
        return (
            self.form.game_name() == self.game.name
            and rules == dict(self.game.rules)
            and self.form.retention_limit() == self.game.retention_limit
        )
