"""Janela modal de progresso com a etapa atual."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)


class ProgressDialog(QDialog):
    """Bloqueia a janela principal enquanto uma operação está em andamento."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
        )
        self.setMinimumWidth(440)
        self._allow_close = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)

        self.stage_label = QLabel("Iniciando…", self)
        self.stage_label.setWordWrap(True)
        self.stage_label.setMinimumHeight(38)
        layout.addWidget(self.stage_label)

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        layout.addWidget(self.bar)

        hint = QLabel(
            "Não feche o aplicativo. Esta janela fecha sozinha ao concluir.",
            self,
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def update_stage(self, message: str) -> None:
        self.stage_label.setText(message)

    def finish(self) -> None:
        self._allow_close = True
        self.accept()

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt)
        if self._allow_close:
            event.accept()
        else:
            event.ignore()
