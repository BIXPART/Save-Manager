"""Executa operações demoradas fora da thread da interface."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


class TaskRunner(QThread):
    """Roda uma função e devolve progresso, sucesso ou falha à interface."""

    progress = Signal(str)
    succeeded = Signal(object)
    failed = Signal(object)

    def __init__(
        self,
        function: Callable[[Callable[[str], None]], object],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._function = function

    def run(self) -> None:  # noqa: D401 (assinatura do QThread)
        try:
            result = self._function(self.progress.emit)
        except Exception as exc:  # a interface mostra o erro
            self.failed.emit(exc)
        else:
            self.succeeded.emit(result)
