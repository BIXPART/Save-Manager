"""Diretórios de dados do aplicativo (Windows e Linux).

O padrão pode ser sobrescrito pela variável de ambiente
``SAVE_MANAGER_DATA_DIR``, útil para testes e execução portátil.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "SaveManager"
DATA_DIR_ENV = "SAVE_MANAGER_DATA_DIR"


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


def database_path() -> Path:
    return app_data_dir() / "save_manager.db"


def icons_dir() -> Path:
    return app_data_dir() / "icons"


def temp_dir() -> Path:
    return app_data_dir() / "temp"


def snapshots_dir() -> Path:
    return app_data_dir() / "snapshots"


def locks_dir() -> Path:
    return app_data_dir() / "locks"
