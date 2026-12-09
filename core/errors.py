"""Erros comuns das operações do Save Manager."""

from __future__ import annotations

from typing import Iterable


class SaveManagerError(RuntimeError):
    """Erro conhecido e seguro para mostrar ao usuário."""


class ConfigurationError(SaveManagerError):
    """Configuração incompleta ou inválida."""


class OperationLockedError(SaveManagerError):
    """Já existe uma operação em andamento para o jogo."""


class NotAuthenticatedError(SaveManagerError):
    """Usuário ainda não autorizou o acesso ao Google Drive."""


class DriveError(SaveManagerError):
    """Falha segura ao conversar com o Google Drive."""


class ManifestError(SaveManagerError):
    """game.json ou index.json inválido."""


class OperationError(SaveManagerError):
    """Falha de SAVE/LOAD com etapa e log para diagnóstico."""

    def __init__(
        self,
        message: str,
        *,
        stage: str | None = None,
        log: Iterable[str] = (),
        rolled_back: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.log = tuple(log)
        self.rolled_back = rolled_back

    def formatted_log(self) -> str:
        lines = list(self.log)
        if self.stage:
            lines.append(f"Etapa: {self.stage}")
        if self.rolled_back is True:
            lines.append(
                "O estado anterior foi restaurado e verificado pelo snapshot."
            )
        elif self.rolled_back is False:
            lines.append(
                "ATENÇÃO: o rollback não pôde ser confirmado. "
                "O snapshot de segurança foi preservado."
            )
        lines.append(f"Erro: {self}")
        return "\n".join(lines)
