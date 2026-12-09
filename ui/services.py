"""Monta os serviços de SAVE/LOAD e Drive sob demanda."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from cloud.google_drive import DriveRepository, build_drive_client
from core import app_paths
from core.backup_manager import BackupManager
from core.cloud_service import CloudService
from core.restore_manager import RestoreManager


def _default_cloud_factory(manager, warn: Callable[[str], None]) -> CloudService:
    client = build_drive_client(interactive=True, warn=warn)
    repository = DriveRepository(client)
    return CloudService(manager, repository, warn=warn)


class ServiceBundle:
    """Cria a conexão com o Drive apenas quando a primeira operação começa."""

    def __init__(
        self,
        manager,
        *,
        cloud_factory: Callable[[], CloudService] | None = None,
        temp_root: str | Path | None = None,
        snapshots_root: str | Path | None = None,
        locks_dir: str | Path | None = None,
    ) -> None:
        self.manager = manager
        self.temp_root = Path(temp_root or app_paths.temp_dir())
        self.snapshots_root = Path(
            snapshots_root or app_paths.snapshots_dir()
        )
        self.locks_dir = Path(locks_dir or app_paths.locks_dir())
        self.warnings: list[str] = []
        self._cloud_factory = cloud_factory or (
            lambda: _default_cloud_factory(self.manager, self._warn)
        )
        self._cloud: CloudService | None = None
        self._backup: BackupManager | None = None
        self._restore: RestoreManager | None = None
        self._lock = threading.Lock()

    def _warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def _ensure(self) -> None:
        if self._cloud is not None:
            return
        with self._lock:
            if self._cloud is not None:
                return
            cloud = self._cloud_factory()
            self._backup = BackupManager(
                self.manager,
                cloud,
                temp_root=self.temp_root,
                locks_dir=self.locks_dir,
            )
            self._restore = RestoreManager(
                self.manager,
                cloud,
                temp_root=self.temp_root,
                snapshots_root=self.snapshots_root,
                locks_dir=self.locks_dir,
            )
            self._cloud = cloud

    @property
    def cloud(self) -> CloudService:
        self._ensure()
        assert self._cloud is not None
        return self._cloud

    @property
    def backup(self) -> BackupManager:
        self._ensure()
        assert self._backup is not None
        return self._backup

    @property
    def restore(self) -> RestoreManager:
        self._ensure()
        assert self._restore is not None
        return self._restore

    def take_warnings(self) -> list[str]:
        warnings = list(self.warnings)
        self.warnings.clear()
        return warnings
