"""Bandeja superior com menu hambúrguer e seleção de jogos."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QMenu,
    QToolButton,
    QWidget,
)

from database.models import Game
from ui.icons import load_game_icon


class GameTray(QWidget):
    """Barra azul-escura com os jogos cadastrados."""

    game_selected = Signal(str)
    add_game_requested = Signal()
    import_game_requested = Signal()
    settings_requested = Signal(str)

    def __init__(self, icons_dir: str | Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopTray")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(64)
        self.icons_dir = Path(icons_dir)

        self._games: list[Game] = []
        self._selected_id: str | None = None
        self._buttons: dict[str, QToolButton] = {}
        self._effects: dict[str, QGraphicsOpacityEffect] = {}
        self._expanded = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        self.menu_button = QToolButton(self)
        self.menu_button.setObjectName("MenuButton")
        self.menu_button.setText("☰")
        self.menu_button.setToolTip("Mostrar ou ocultar jogos")
        self.menu_button.setCheckable(True)
        self.menu_button.setFixedSize(40, 40)
        self.menu_button.clicked.connect(self._toggle)
        layout.addWidget(self.menu_button)

        self.games_container = QWidget(self)
        self.games_layout = QHBoxLayout(self.games_container)
        self.games_layout.setContentsMargins(0, 0, 0, 0)
        self.games_layout.setSpacing(8)
        layout.addWidget(self.games_container)

        layout.addStretch(1)

        self.add_button = QToolButton(self)
        self.add_button.setObjectName("AddButton")
        self.add_button.setText("+")
        self.add_button.setToolTip("Adicionar jogo")
        self.add_button.setFixedSize(40, 40)
        self.add_button.clicked.connect(
            lambda: self.add_game_requested.emit()
        )
        layout.addWidget(self.add_button)

        self.import_button = QToolButton(self)
        self.import_button.setObjectName("ImportButton")
        self.import_button.setText("↓")
        self.import_button.setToolTip("Importar jogos do Google Drive")
        self.import_button.setFixedSize(40, 40)
        self.import_button.clicked.connect(
            lambda: self.import_game_requested.emit()
        )
        layout.addWidget(self.import_button)

        self._update_visibility()

    # -- estado ---------------------------------------------------------

    def set_games(
        self, games: list[Game], selected_id: str | None = None
    ) -> None:
        self._games = list(games)
        self._selected_id = selected_id

        while self.games_layout.count():
            item = self.games_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self._buttons.clear()
        self._effects.clear()

        for game in self._games:
            self.games_layout.addWidget(self._create_game_button(game))

        if not self._games:
            self._expanded = True

        self._update_selection()
        self._update_visibility()

    def set_selected(self, game_id: str | None) -> None:
        if game_id == self._selected_id:
            return
        self._selected_id = game_id
        self._update_selection()
        self._update_visibility()

    def set_expanded(self, expanded: bool) -> None:
        if not self._games:
            expanded = True
        self._expanded = expanded
        self._update_visibility()

    def is_expanded(self) -> bool:
        return self._expanded

    def game_button(self, game_id: str) -> QToolButton | None:
        return self._buttons.get(game_id)

    # -- construção -----------------------------------------------------

    def _create_game_button(self, game: Game) -> QToolButton:
        button = QToolButton(self.games_container)
        button.setObjectName("GameButton")
        button.setFixedSize(48, 48)
        button.setIconSize(QSize(38, 38))
        button.setIcon(load_game_icon(game, self.icons_dir))
        button.setToolTip(game.name)
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.clicked.connect(
            lambda _checked=False, game_id=game.id: self.game_selected.emit(
                game_id
            )
        )
        button.customContextMenuRequested.connect(
            lambda position, game_id=game.id, widget=button: self._open_menu(
                game_id, widget.mapToGlobal(position)
            )
        )
        self._buttons[game.id] = button

        effect = QGraphicsOpacityEffect(button)
        button.setGraphicsEffect(effect)
        self._effects[game.id] = effect
        return button

    def _open_menu(self, game_id: str, global_position: QPoint) -> None:
        menu = QMenu(self)
        settings_action = menu.addAction("Configurações")
        settings_action.triggered.connect(
            lambda: self.settings_requested.emit(game_id)
        )
        menu.exec(global_position)

    # -- atualização ----------------------------------------------------

    def _toggle(self, checked: bool) -> None:
        self.set_expanded(checked)

    def _update_selection(self) -> None:
        for game_id, button in self._buttons.items():
            selected = game_id == self._selected_id
            button.setProperty("selected", selected)
            button.style().unpolish(button)
            button.style().polish(button)

            effect = self._effects.get(game_id)
            if effect is not None:
                effect.setOpacity(1.0 if selected else 0.45)

    def _update_visibility(self) -> None:
        self.menu_button.setChecked(self._expanded)
        self.add_button.setVisible(self._expanded)
        self.import_button.setVisible(self._expanded)
        for game_id, button in self._buttons.items():
            button.setVisible(
                self._expanded or game_id == self._selected_id
            )
