"""Seleção de backup e prévia do plano de LOAD."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloud.manifest import VersionInfo
from core.errors import SaveManagerError
from core.restore_manager import LoadPlan, build_load_plan
from database.models import Game
from ui.error_dialog import ErrorDialog


def _format_timestamp(value: str) -> str:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%d/%m/%Y %H:%M")


def _format_size(value: int) -> str:
    amount = float(max(value, 0))
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{value} B"


class LoadDialog(QDialog):
    """Escolhe uma versão e confirma o plano antes de restaurar."""

    def __init__(
        self,
        game: Game,
        versions: list[VersionInfo],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.game = game
        self.versions = sorted(
            versions, key=lambda item: item.sort_key, reverse=True
        )
        self.selected_version: VersionInfo | None = None
        self.plan: LoadPlan | None = None

        self.setWindowTitle(f"LOAD — {game.name}")
        self.setModal(True)
        self.resize(760, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._build_selection_page())
        self.stack.addWidget(self._build_preview_page())
        layout.addWidget(self.stack, 1)

        self.buttons = QHBoxLayout()
        self.buttons.addStretch(1)
        self.cancel_button = QPushButton("Cancelar", self)
        self.cancel_button.setObjectName("SecondaryButton")
        self.cancel_button.clicked.connect(self.reject)
        self.buttons.addWidget(self.cancel_button)

        self.continue_button = QPushButton("Continuar", self)
        self.continue_button.clicked.connect(self._show_preview)
        self.buttons.addWidget(self.continue_button)

        self.back_button = QPushButton("Voltar", self)
        self.back_button.setObjectName("SecondaryButton")
        self.back_button.clicked.connect(self._show_selection)
        self.buttons.addWidget(self.back_button)

        self.confirm_button = QPushButton("Confirmar LOAD", self)
        self.confirm_button.setObjectName("LoadButton")
        self.confirm_button.clicked.connect(self.accept)
        self.buttons.addWidget(self.confirm_button)

        layout.addLayout(self.buttons)
        self._show_selection()

    # -- páginas -------------------------------------------------------

    def _build_selection_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Escolha uma versão do Google Drive", page)
        title.setObjectName("GameName")
        layout.addWidget(title)

        hint = QLabel(
            "As versões são ordenadas da mais recente para a mais antiga.",
            page,
        )
        hint.setObjectName("Hint")
        layout.addWidget(hint)

        self.table = QTableWidget(0, 4, page)
        self.table.setHorizontalHeaderLabels(
            ["Versão", "Data", "Tamanho", "Arquivo"]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        layout.addWidget(self.table, 1)

        for version in self.versions:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                str(version.version),
                _format_timestamp(version.created_at),
                _format_size(version.size),
                version.filename,
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (0, 1, 2):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )
                self.table.setItem(row, column, item)

        if self.versions:
            self.table.selectRow(0)
        return page

    def _build_preview_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Prévia do plano de LOAD", page)
        title.setObjectName("GameName")
        layout.addWidget(title)

        warning = QLabel(
            "Os caminhos abaixo serão modificados. Se alguma etapa falhar, "
            "a operação é interrompida e o estado anterior é recuperado.",
            page,
        )
        warning.setObjectName("Hint")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        self.preview = QPlainTextEdit(page)
        self.preview.setReadOnly(True)
        self.preview.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        layout.addWidget(self.preview, 1)
        return page

    # -- ações ---------------------------------------------------------

    def _show_selection(self) -> None:
        self.stack.setCurrentIndex(0)
        self.continue_button.show()
        self.cancel_button.show()
        self.back_button.hide()
        self.confirm_button.hide()

    def _show_preview(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.versions):
            return
        version = self.versions[row]
        try:
            plan = build_load_plan(self.game, version)
        except (SaveManagerError, ValueError) as exc:
            ErrorDialog(
                "LOAD",
                f"Não foi possível calcular o plano: {exc}",
                "",
                self,
            ).exec()
            return

        self.selected_version = version
        self.plan = plan
        self.preview.setPlainText("\n".join(plan.preview_lines()))
        self.stack.setCurrentIndex(1)
        self.continue_button.hide()
        self.cancel_button.hide()
        self.back_button.show()
        self.confirm_button.show()

    def chosen_version(self) -> VersionInfo | None:
        return self.selected_version

    def chosen_plan(self) -> LoadPlan | None:
        return self.plan
