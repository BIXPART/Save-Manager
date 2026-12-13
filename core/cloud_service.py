"""Serviço que combina o banco local com o repositório do Google Drive."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable

from cloud.google_drive import DriveRepository
from cloud.manifest import (
    GameManifest,
    IconPayload,
    IndexDocument,
    VersionInfo,
    utc_now,
)
from core.errors import ConfigurationError
from core.version import APP_VERSION
from database.models import Game


class CloudService:
    """Sincroniza configuração, índice e backups de um jogo com o Drive."""

    def __init__(
        self,
        game_manager,
        repository: DriveRepository,
        *,
        app_version: str = APP_VERSION,
        warn: Callable[[str], None] | None = None,
    ) -> None:
        self.gm = game_manager
        self.repository = repository
        self.app_version = app_version
        self.warn = warn
        self.last_index_rebuilt = False

    # -- pastas --------------------------------------------------------

    def ensure_folders(self, game: Game) -> tuple[str, str]:
        folder_id, recovery_id = self.gm.get_drive_folders(game.id)
        folder_id, recovery_id = self.repository.ensure_game_folders(
            game.id, folder_id, recovery_id
        )
        if (folder_id, recovery_id) != self.gm.get_drive_folders(game.id):
            self.gm.set_drive_folders(game.id, folder_id, recovery_id)
        return folder_id, recovery_id

    # -- game.json -----------------------------------------------------

    def _manifest(self, game: Game) -> GameManifest:
        icon: IconPayload | None = None
        icon_path = self.gm.icon_file(game)
        if icon_path is not None and icon_path.is_file():
            try:
                if icon_path.stat().st_size <= 5 * 1024 * 1024:
                    icon = IconPayload(
                        filename=icon_path.name,
                        data=icon_path.read_bytes(),
                    )
            except OSError:
                icon = None
        return GameManifest(
            game_id=game.id,
            name=game.name,
            rules={
                os_name: rules for os_name, rules in game.rules.items()
            },
            updated_at=game.updated_at,
            icon=icon,
            retention_limit=getattr(game, "retention_limit", 10),
        )

    def sync_manifest(self, game: Game, *, force: bool = False) -> None:
        folder_id, _recovery_id = self.ensure_folders(game)
        manifest = self._manifest(game)
        existing = None
        existing_id = None
        try:
            existing, existing_id = self.repository.read_game_manifest(folder_id)
        except Exception:
            existing = None
            existing_id = None
        if not force and existing is not None and existing.to_dict() == manifest.to_dict():
            return
        self.repository.write_game_manifest(
            manifest, folder_id, existing_id=existing_id
        )

    # -- índice --------------------------------------------------------

    def list_versions(self, game: Game) -> list[VersionInfo]:
        _folder_id, recovery_id = self.ensure_folders(game)
        versions, rebuilt = self.repository.read_versions(
            game.id, recovery_id
        )
        self.last_index_rebuilt = rebuilt
        self.gm.replace_version_cache(game.id, versions)
        return versions

    def write_index(
        self, game: Game, versions: Iterable[VersionInfo]
    ) -> list[VersionInfo]:
        _folder_id, recovery_id = self.ensure_folders(game)
        ordered = sorted(versions, key=lambda item: item.sort_key)
        self.repository.write_index(
            IndexDocument(
                game_id=game.id,
                versions=tuple(ordered),
                updated_at=utc_now(),
            ),
            recovery_id,
        )
        self.gm.replace_version_cache(game.id, ordered)
        return ordered

    def rebuild_index(self, game: Game) -> list[VersionInfo]:
        _folder_id, recovery_id = self.ensure_folders(game)
        versions = self.repository.rebuild_index(game.id, recovery_id)
        self.gm.replace_version_cache(game.id, versions)
        return versions

    # -- backups -------------------------------------------------------

    def upload_backup(
        self,
        game: Game,
        local_path: str | Path,
        *,
        version: int,
        sha256: str,
        created_at: str,
    ):
        _folder_id, recovery_id = self.ensure_folders(game)
        return self.repository.upload_backup(
            recovery_id,
            local_path,
            version=version,
            sha256=sha256,
            created_at=created_at,
            app_version=self.app_version,
        )

    def download_backup(
        self, game: Game, filename: str, destination: str | Path
    ):
        _folder_id, recovery_id = self.ensure_folders(game)
        return self.repository.download_backup(
            recovery_id, filename, destination
        )

    def delete_backup(self, game: Game, filename: str) -> None:
        _folder_id, recovery_id = self.ensure_folders(game)
        self.repository.delete_backup(recovery_id, filename)

    # -- importação ----------------------------------------------------

    def list_remote_games(self) -> list[GameManifest]:
        root = self.repository.root_id()
        manifests: list[GameManifest] = []
        for item in self.repository.client.list_children(root):
            if not item.is_folder:
                continue
            try:
                manifest, _file_id = self.repository.read_game_manifest(item.id)
            except Exception:
                continue
            if manifest is not None:
                manifests.append(manifest)
        manifests.sort(key=lambda item: item.name.casefold())
        return manifests

    def import_manifest(self, manifest: GameManifest) -> Game:
        game, _created = self.gm.import_manifest(manifest)
        folder_id, recovery_id = self.repository.ensure_game_folders(game.id)
        self.gm.set_drive_folders(game.id, folder_id, recovery_id)
        return game


def require_manifest_game(manifest: GameManifest) -> GameManifest:
    if not manifest.rules:
        raise ConfigurationError(
            "O game.json remoto não contém regras para Windows ou Linux."
        )
    return manifest
