"""Snapshot local de segurança criado antes das modificações do LOAD.

O snapshot fica fora dos ``save_roots`` e contém um manifesto com hash de cada
arquivo. A restauração do snapshot só é considerada concluída depois de
verificar novamente todos os hashes.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable

from core.errors import OperationError
from core.file_manager import atomic_copy, ensure_free_space, sha256_file
from core.path_safety import ensure_within, is_within

SNAPSHOT_SCHEMA_VERSION = 1
_MARGIN = 16 * 1024 * 1024


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class SnapshotFile:
    original: Path
    stored: str
    sha256: str
    size: int
    mode: int


@dataclass(frozen=True)
class Snapshot:
    path: Path
    game_id: str
    operation_id: int | None
    roots: tuple[Path, ...]
    files: tuple[SnapshotFile, ...]
    directories: tuple[tuple[Path, int], ...]
    created_at: str
    total_size: int

    @property
    def original_paths(self) -> frozenset[str]:
        return frozenset(
            os.path.normcase(os.path.realpath(item.original))
            for item in self.files
        )

    def manifest_dict(self) -> dict:
        return {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            "game_id": self.game_id,
            "operation_id": self.operation_id,
            "created_at": self.created_at,
            "roots": [str(root) for root in self.roots],
            "directories": [
                {"path": str(path), "mode": mode}
                for path, mode in self.directories
            ],
            "files": [
                {
                    "original": str(item.original),
                    "stored": item.stored,
                    "sha256": item.sha256,
                    "size": item.size,
                    "mode": item.mode,
                }
                for item in self.files
            ],
        }


def _unique_existing(files: Iterable[Path]) -> list[Path]:
    result: dict[str, Path] = {}
    for path in files:
        try:
            if not path.exists() or not path.is_file():
                continue
            key = os.path.normcase(os.path.realpath(path))
        except OSError:
            continue
        result.setdefault(key, path)
    return [result[key] for key in sorted(result)]


def _unique_directories(directories: Iterable[Path]) -> list[tuple[Path, int]]:
    result: dict[str, tuple[Path, int]] = {}
    for path in directories:
        try:
            if not path.is_dir() or path.is_symlink():
                continue
            key = os.path.normcase(os.path.realpath(path))
            result.setdefault(key, (path, stat.S_IMODE(path.stat().st_mode)))
        except OSError:
            continue
    ordered = sorted(
        result.values(), key=lambda item: len(item[0].parts)
    )
    return ordered


def create_snapshot(
    *,
    game_id: str,
    operation_id: int | None,
    files: Iterable[Path],
    directories: Iterable[Path],
    roots: Iterable[str | Path],
    snapshots_root: str | Path,
    game_manager=None,
) -> Snapshot:
    """Cria, grava e verifica um snapshot antes de qualquer modificação."""
    root_paths = tuple(Path(os.path.realpath(root)) for root in roots)
    if not root_paths:
        raise OperationError(
            "Não há save_roots para validar o snapshot de segurança."
        )

    selected_files = _unique_existing(files)
    for path in selected_files:
        ensure_within(Path(os.path.realpath(path)), root_paths)

    selected_dirs = _unique_directories(directories)
    for path, _mode in selected_dirs:
        ensure_within(Path(os.path.realpath(path)), root_paths)

    total_size = sum(path.stat().st_size for path in selected_files)
    snapshots_root = Path(snapshots_root)
    snapshots_real = Path(os.path.realpath(snapshots_root))
    for root in root_paths:
        if is_within(snapshots_real, root):
            raise OperationError(
                "O snapshot de segurança não pode ficar dentro de um "
                f"save_root: {snapshots_root}"
            )
    snapshots_root.mkdir(parents=True, exist_ok=True)
    ensure_free_space(
        snapshots_root, total_size + _MARGIN, "para o snapshot de segurança"
    )

    created_at = _utc_now()
    name = (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    snapshot_path = snapshots_root / name
    files_dir = snapshot_path / "files"
    files_dir.mkdir(parents=True, exist_ok=False)

    entries: list[SnapshotFile] = []
    try:
        for index, original in enumerate(selected_files):
            stored = f"{index:06d}.bin"
            destination = files_dir / stored
            digest = atomic_copy(original, destination)
            if destination.stat().st_size != original.stat().st_size:
                raise OperationError(
                    f"O snapshot não preservou o tamanho de {original}."
                )
            entries.append(
                SnapshotFile(
                    original=original,
                    stored=stored,
                    sha256=digest,
                    size=destination.stat().st_size,
                    mode=stat.S_IMODE(original.stat().st_mode),
                )
            )

        snapshot = Snapshot(
            path=snapshot_path,
            game_id=game_id,
            operation_id=operation_id,
            roots=root_paths,
            files=tuple(entries),
            directories=tuple(selected_dirs),
            created_at=created_at,
            total_size=total_size,
        )

        manifest_path = snapshot_path / "snapshot.json"
        temporary = snapshot_path / "snapshot.json.tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(
                snapshot.manifest_dict(),
                handle,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, manifest_path)

        verify_snapshot(snapshot)
    except BaseException:
        shutil.rmtree(snapshot_path, ignore_errors=True)
        raise

    if game_manager is not None:
        game_manager.record_snapshot(
            game_id, operation_id, str(snapshot_path), None
        )
    return snapshot


def verify_snapshot(snapshot: Snapshot) -> None:
    """Confere que todos os arquivos do snapshot existem e têm o hash esperado."""
    for item in snapshot.files:
        stored = snapshot.path / "files" / item.stored
        if not stored.is_file():
            raise OperationError(
                f"Arquivo do snapshot ausente: {stored}"
            )
        if stored.stat().st_size != item.size:
            raise OperationError(
                f"Arquivo do snapshot com tamanho incorreto: {stored}"
            )
        if sha256_file(stored) != item.sha256:
            raise OperationError(
                f"Arquivo do snapshot com hash incorreto: {stored}"
            )


def load_manifest(path: str | Path) -> Snapshot:
    """Lê um snapshot já gravado (usado para auditoria e rollback)."""
    path = Path(path)
    manifest_path = path / "snapshot.json"
    if not manifest_path.is_file():
        raise OperationError(f"Manifesto de snapshot ausente: {manifest_path}")

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if data.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
            raise OperationError("Versão de snapshot não suportada.")
        roots = tuple(Path(value) for value in data["roots"])
        files = tuple(
            SnapshotFile(
                original=Path(item["original"]),
                stored=str(item["stored"]),
                sha256=str(item["sha256"]),
                size=int(item["size"]),
                mode=int(item.get("mode", 0o600)),
            )
            for item in data["files"]
        )
        directories = tuple(
            (Path(item["path"]), int(item.get("mode", 0o700)))
            for item in data.get("directories", ())
        )
        return Snapshot(
            path=path,
            game_id=str(data["game_id"]),
            operation_id=data.get("operation_id"),
            roots=roots,
            files=files,
            directories=directories,
            created_at=str(data["created_at"]),
            total_size=sum(item.size for item in files),
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise OperationError(
            f"Manifesto de snapshot inválido: {manifest_path}"
        ) from exc


def restore_snapshot(snapshot: Snapshot) -> list[Path]:
    """Recria diretórios e arquivos do snapshot, verificando cada hash."""
    if not snapshot.roots:
        raise OperationError("O snapshot não contém save_roots.")

    for directory, mode in snapshot.directories:
        ensure_within(Path(os.path.realpath(directory)), snapshot.roots)
        directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(directory, mode)
        except OSError:
            pass

    restored: list[Path] = []
    for item in snapshot.files:
        ensure_within(Path(os.path.realpath(item.original)), snapshot.roots)
        stored = snapshot.path / "files" / item.stored
        if not stored.is_file():
            raise OperationError(
                f"Não foi possível recuperar {item.original}: "
                f"arquivo do snapshot ausente."
            )
        item.original.parent.mkdir(parents=True, exist_ok=True)
        digest = atomic_copy(stored, item.original)
        if digest != item.sha256:
            raise OperationError(
                f"Hash incorreto ao recuperar {item.original}."
            )
        try:
            os.chmod(item.original, item.mode)
        except OSError:
            pass
        restored.append(item.original)

    for item in snapshot.files:
        if not item.original.is_file():
            raise OperationError(
                f"Arquivo não foi recuperado: {item.original}"
            )
        if sha256_file(item.original) != item.sha256:
            raise OperationError(
                f"Hash final incorreto após recuperação: {item.original}"
            )
    return restored


def remove_created_files(
    targets: Iterable[Path],
    snapshot: Snapshot,
) -> None:
    """Remove arquivos criados pelo LOAD que não existiam no snapshot."""
    protected = snapshot.original_paths
    for target in targets:
        key = os.path.normcase(os.path.realpath(target))
        if key in protected:
            continue
        if target.is_symlink():
            target.unlink(missing_ok=True)
        elif target.is_file():
            target.unlink(missing_ok=True)
