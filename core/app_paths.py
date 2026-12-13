"""Diretórios de dados e de backups locais do aplicativo.

Os dados internos (banco, ícones, temporários e locks) ficam no diretório de
dados do usuário. Os backups locais ficam na pasta do programa, ao lado do
executável ou da raiz do repositório clonado, para que o usuário os encontre
facilmente.

Os caminhos podem ser sobrescritos para testes ou execução portátil:

- ``SAVE_MANAGER_DATA_DIR``: banco, ícones, temporários e locks;
- ``SAVE_MANAGER_BACKUPS_DIR``: pasta raiz dos backups locais.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "SaveManager"
DATA_DIR_ENV = "SAVE_MANAGER_DATA_DIR"
BACKUPS_DIR_ENV = "SAVE_MANAGER_BACKUPS_DIR"
BACKUPS_DIR_NAME = "backups"


def app_data_dir() -> Path:
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser()

    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(
            Path.home() / ".local" / "share"
        )

    return Path(base) / APP_DIR_NAME


def program_dir() -> Path:
    """Pasta do executável instalado ou da raiz do projeto em código-fonte."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def backups_dir() -> Path:
    """Pasta raiz dos backups locais, dentro da pasta do programa.

    Em instalações somente leitura, defina ``SAVE_MANAGER_BACKUPS_DIR`` para
    uma pasta gravável. O aplicativo nunca move backups silenciosamente.
    """
    override = os.environ.get(BACKUPS_DIR_ENV)
    if override:
        return Path(override).expanduser()
    return program_dir() / BACKUPS_DIR_NAME


def database_path() -> Path:
    return app_data_dir() / "save_manager.db"


def icons_dir() -> Path:
    return app_data_dir() / "icons"


def temp_dir() -> Path:
    return app_data_dir() / "temp"


def locks_dir() -> Path:
    return app_data_dir() / "locks"
