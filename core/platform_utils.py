"""Detecção do sistema operacional usado pelas regras do jogo."""

from __future__ import annotations

import sys

from core.errors import ConfigurationError
from database.models import LINUX, WINDOWS


def current_os_name() -> str:
    if sys.platform == "win32":
        return WINDOWS
    if sys.platform.startswith("linux"):
        return LINUX
    raise ConfigurationError(
        f"Sistema operacional não suportado: {sys.platform}. "
        "O Save Manager suporta Windows e Linux."
    )
