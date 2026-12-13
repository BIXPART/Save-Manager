"""Cópia local dos backups validados enviados ao Google Drive.

O Drive continua sendo a fonte da verdade. Esta cópia extra permite ao usuário
encontrar os últimos pacotes na pasta ``backups`` do programa, sem
depender da nuvem. A cópia só acontece depois que o upload e o ``index.json``
forem validados.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from cloud.manifest import VersionInfo
from core.errors import OperationError
from core.file_manager import atomic_copy, ensure_free_space, sha256_file
from database.models import RETENTION_DEFAULT, validate_retention_limit

LOCAL_RETENTION_LIMIT = 10
_BACKUP_NAME = re.compile(r"^backup_(\d+)\.zip$")
_MARGIN = 16 * 1024 * 1024


@dataclass(frozen=True)
class LocalBackupResult:
    path: Path
    warnings: tuple[str, ...]


def store_local_backup(
    saves_dir: str | Path,
    source: str | Path,
    version: VersionInfo,
    expected_sha256: str,
    retention_limit: int = LOCAL_RETENTION_LIMIT,
) -> LocalBackupResult:
    """Copia um ZIP já validado e aplica a retenção local do jogo."""
    try:
        retention_limit = validate_retention_limit(int(retention_limit))
    except (TypeError, ValueError):
        retention_limit = RETENTION_DEFAULT
    saves_dir = Path(saves_dir)
    source = Path(source)
    filename = Path(version.filename).name
    if filename != version.filename or not _BACKUP_NAME.fullmatch(filename):
        raise OperationError(
            f"Nome de backup inválido para a cópia local: {version.filename!r}"
        )
    if not source.is_file():
        raise OperationError(
            f"O ZIP validado não está mais disponível: {source}"
        )

    try:
        saves_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OperationError(
            f"Não foi possível criar a pasta local de backups {saves_dir}: "
            f"{exc}"
        ) from exc

    ensure_free_space(
        saves_dir,
        source.stat().st_size + _MARGIN,
        "para copiar o backup para a pasta local",
    )

    destination = saves_dir / filename
    digest = atomic_copy(source, destination)
    if destination.stat().st_size != source.stat().st_size:
        destination.unlink(missing_ok=True)
        raise OperationError(
            f"A cópia local de {filename} ficou com tamanho incorreto."
        )
    if digest != expected_sha256 or sha256_file(destination) != expected_sha256:
        destination.unlink(missing_ok=True)
        raise OperationError(
            f"A cópia local de {filename} não confere com o SHA-256 validado."
        )

    warnings = _apply_local_retention(saves_dir, destination, retention_limit)
    return LocalBackupResult(destination, tuple(warnings))


def _apply_local_retention(
    saves_dir: Path, new_backup: Path, limit: int = LOCAL_RETENTION_LIMIT
) -> list[str]:
    candidates: list[tuple[int, str, Path]] = []
    for path in saves_dir.iterdir():
        if not path.is_file():
            continue
        match = _BACKUP_NAME.fullmatch(path.name)
        if match is None:
            continue
        candidates.append((int(match.group(1)), path.name, path))

    candidates.sort(key=lambda item: (item[0], item[1]))
    excess = candidates[:-limit] if limit else []
    warnings: list[str] = []
    for _version, _name, path in excess:
        if path == new_backup:
            continue
        try:
            path.unlink()
        except OSError as exc:
            warnings.append(
                f"Não foi possível remover o backup local antigo "
                f"{path.name}: {exc}"
            )
    return warnings
