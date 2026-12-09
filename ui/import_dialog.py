"""Seleção de um jogo remoto para importar via ``game.json``."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloud.manifest import GameManifest


def _format_timestamp(value: str) -> str:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%d/%m/%Y %H:%M")


class ImportDialog(QDialog):
    """Lista os jogos encontrados no Drive e devolve o escolhido."""

    def __init__(
        self,
        manifests: list[GameManifest],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.manifests = list(manifests)
        self.selected_manifest: GameManifest | None = None

        self.setWindowTitle("Importar do Google Drive")
        self.setModal(True)
        self.resize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        title = QLabel(
            "Escolha o jogo que deseja importar. O UUID e as regras "
            "configuradas no game.json serão preservados.",
            self,
        )
        title.setWordWrap(True)
        layout.addWidget(title)

        self.list_widget = QListWidget(self)
        for manifest in self.manifests:
            item = QListWidgetItem(
                f"{manifest.name} — atualizado em "
                f"{_format_timestamp(manifest.updated_at)}"
            )
            item.setData(Qt.ItemDataRole.UserRole, manifest.game_id)
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        layout.addWidget(self.list_widget, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok is not None:
            ok.setText("Importar")
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel is not None:
            cancel.setText("Cancelar")
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_selection(self) -> None:
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self.manifests):
            return
        self.selected_manifest = self.manifests[row]
        self.accept()
