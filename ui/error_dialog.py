"""Janela de erro com o log seguro da operação."""

from __future__ import annotations

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.errors import OperationError


class ErrorDialog(QDialog):
    """Mostra mensagem e log sem expor tokens ou credenciais."""

    def __init__(
        self,
        title: str,
        message: str,
        log: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(720, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        label = QLabel(message, self)
        label.setWordWrap(True)
        layout.addWidget(label)

        if log:
            editor = QPlainTextEdit(self)
            editor.setReadOnly(True)
            editor.setPlainText(log)
            editor.setFont(QFontDatabase.systemFont(
                QFontDatabase.SystemFont.FixedFont
            ))
            layout.addWidget(editor, 1)

            copy_button = QPushButton("Copiar log", self)
            copy_button.setObjectName("SecondaryButton")
            copy_button.clicked.connect(
                lambda: QApplication.clipboard().setText(editor.toPlainText())
            )
            layout.addWidget(copy_button, 0)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close, self
        )
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


def show_operation_error(
    parent: QWidget | None, title: str, exc: BaseException
) -> None:
    if isinstance(exc, OperationError):
        message = str(exc)
        log = exc.formatted_log()
    else:
        message = str(exc) or "Ocorreu uma falha inesperada."
        log = f"Erro: {message}"
    dialog = ErrorDialog(title, message, log, parent)
    dialog.exec()
