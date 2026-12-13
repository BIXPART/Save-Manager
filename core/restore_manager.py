"""Fluxo LOAD: download validado, snapshot, purge, restauração e rollback."""

from __future__ import annotations

import os
import shutil
import zipfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from cloud.manifest import VersionInfo
from core import app_paths
from core.cloud_service import CloudService
from core.errors import (
    ConfigurationError,
    OperationError,
    SaveManagerError,
)
from core.file_manager import (
    ensure_free_space,
    ensure_target_parent,
    extract_member,
    resolve_purge_paths,
    sha256_file,
    validate_zip,
)
from core.operation_lock import OperationLock
from core.path_safety import (
    PathSecurityError,
    ensure_within,
    expand_path,
    is_within,
    resolve_path,
    validate_relative_member,
)
from core.platform_utils import current_os_name
from core.snapshot_manager import (
    Snapshot,
    create_snapshot,
    remove_created_files,
    restore_snapshot,
)
from database.models import OPERATION_LOAD, STATUS_FAILED, STATUS_ROLLED_BACK, STATUS_SUCCESS

Progress = Callable[[str], None]


@dataclass(frozen=True)
class LoadItem:
    action: str
    target: Path
    member: str | None = None


@dataclass(frozen=True)
class LoadPlan:
    game_id: str
    version: VersionInfo
    items: tuple[LoadItem, ...]
    purge_files: tuple[Path, ...]
    purge_dirs: tuple[Path, ...]
    restore_entries: tuple[tuple[str, Path], ...]
    roots: tuple[Path, ...]

    def preview_lines(self) -> list[str]:
        lines = [
            f"Versão {self.version.version} — {self.version.filename}",
            "",
        ]
        for item in self.items:
            label = {
                "delete": "APAGAR",
                "overwrite": "SOBRESCREVER",
                "create": "CRIAR",
            }.get(item.action, item.action.upper())
            suffix = (
                f"  (a partir de {item.member})" if item.member else ""
            )
            lines.append(f"{label}  {item.target}{suffix}")
        return lines


@dataclass(frozen=True)
class LoadResult:
    version: VersionInfo
    plan: LoadPlan
    snapshot_path: Path
    files_restored: int
    files_deleted: int



def _automatic_root(member: str, parts: list[str], roots: tuple[Path, ...]) -> Path:
    """Escolhe o save_root do membro quando há mais de um diretório base."""
    if len(roots) == 1:
        return roots[0]
    existing = [root for root in roots if root.joinpath(*parts).exists()]
    if len(existing) == 1:
        return existing[0]
    if len(existing) > 1:
        raise ConfigurationError(
            f"O arquivo {member!r} existe em mais de um diretório base; "
            "não é possível decidir onde restaurar automaticamente. "
            "Mantenha um único diretório base para este jogo."
        )
    parents = [
        root
        for root in roots
        if len(parts) < 2 or root.joinpath(*parts[:-1]).is_dir()
    ]
    if len(parents) == 1:
        return parents[0]
    raise ConfigurationError(
        f"Não foi possível decidir automaticamente onde restaurar "
        f"{member!r} entre os diretórios base configurados. Mantenha um "
        "único diretório base para este jogo ou faça um novo SAVE."
    )


def build_load_plan(game, version: VersionInfo) -> LoadPlan:
    """Calcula exatamente o que o LOAD fará, antes de qualquer modificação."""
    os_name = current_os_name()
    rules = game.rules_for(os_name)
    if not rules.save_roots:
        raise ConfigurationError(
            "Configure os diretórios base (save_roots) na aba "
            f"{'Windows' if os_name == 'windows' else 'Linux'} "
            "das configurações deste jogo antes de usar o LOAD. "
            "Backups feitos em outro sistema operacional são restaurados "
            "normalmente: só é preciso informar onde ficam os saves "
            "neste computador."
        )
    roots = tuple(resolve_path(root) for root in rules.save_roots)

    restore_entries: list[tuple[str, Path]] = []
    targets: dict[str, Path] = {}

    def _add_target(member: str, target: Path) -> None:
        ensure_within(target, roots)
        key = os.path.normcase(os.path.realpath(target))
        if key in targets:
            raise ConfigurationError(
                f"Dois membros apontam para o mesmo destino: {target}"
            )
        if target.exists() and target.is_dir():
            raise ConfigurationError(
                f"O destino da restauração é um diretório: {target}"
            )
        targets[key] = target
        restore_entries.append((member, target))

    if version.members:
        # Restauração automática: cada membro do ZIP volta para o mesmo
        # caminho relativo dentro do save_root correspondente.
        for raw_member in version.members:
            member = validate_relative_member(raw_member, "membro do ZIP")
            parts = member.split("/")
            root = _automatic_root(member, parts, roots)
            lexical = root.joinpath(*parts)
            if os.path.islink(lexical):
                raise PathSecurityError(
                    f"O destino da restauração não pode ser um link "
                    f"simbólico: {lexical}"
                )
            _add_target(member, Path(os.path.realpath(lexical)))
    elif rules.restore_map:
        # Backups antigos, gravados antes da lista de membros no índice:
        # mantém os destinos explícitos já configurados.
        for entry in rules.restore_map:
            member = validate_relative_member(entry.member, "membro do ZIP")
            lexical = expand_path(entry.target)
            if os.path.islink(lexical):
                raise PathSecurityError(
                    f"O destino da restauração não pode ser um link "
                    f"simbólico: {lexical}"
                )
            _add_target(member, resolve_path(entry.target))
    else:
        raise ConfigurationError(
            "Este backup não traz a lista de arquivos nem destinos de "
            "restauração configurados. Faça um novo SAVE para que o LOAD "
            "possa restaurar automaticamente."
        )

    purge_roots, purge_files, purge_dirs = resolve_purge_paths(rules)
    if purge_roots:
        roots = tuple(Path(os.path.realpath(root)) for root in purge_roots)

    items: list[LoadItem] = []
    for path in sorted(purge_files, key=lambda item: item.parts, reverse=True):
        ensure_within(Path(os.path.realpath(path)), roots)
        items.append(LoadItem(action="delete", target=path))
    for member, target in restore_entries:
        action = "overwrite" if target.exists() else "create"
        items.append(LoadItem(action=action, target=target, member=member))

    if not items:
        raise ConfigurationError(
            "O plano de LOAD está vazio: nada seria apagado ou restaurado."
        )

    return LoadPlan(
        game_id=game.id,
        version=version,
        items=tuple(items),
        purge_files=tuple(sorted(purge_files)),
        purge_dirs=tuple(purge_dirs),
        restore_entries=tuple(restore_entries),
        roots=roots,
    )


class RestoreManager:
    """Executa o LOAD com todas as etapas de segurança do AGENTS.md."""

    def __init__(
        self,
        game_manager,
        cloud: CloudService,
        *,
        temp_root: str | Path | None = None,
        locks_dir: str | Path | None = None,
    ) -> None:
        self.gm = game_manager
        self.cloud = cloud
        self.temp_root = Path(temp_root or app_paths.temp_dir())
        self.locks_dir = Path(locks_dir or app_paths.locks_dir())

    def load(
        self,
        game,
        version: VersionInfo,
        progress: Progress | None = None,
    ) -> LoadResult:
        report = progress or (lambda _message: None)
        log: list[str] = []
        stage = "Preparando"

        def step(message: str) -> None:
            nonlocal stage
            stage = message
            log.append(message)
            report(message)

        with OperationLock(self.locks_dir, game.id):
            operation_id = None
            temp_work: Path | None = None
            snapshot: Snapshot | None = None
            modifications_started = False
            created_dirs: list[Path] = []
            try:
                operation_id = self.gm.start_operation(
                    game.id, OPERATION_LOAD, stage=stage
                )
                step("Calculando o plano de LOAD")
                plan = build_load_plan(game, version)
                log.extend(plan.preview_lines())

                step("Preparando a pasta local de backups")
                try:
                    local_dir = self.gm.ensure_local_backup_dir(game)
                except OSError as exc:
                    raise OperationError(
                        "Não foi possível criar a pasta local de backups "
                        f"para o snapshot de segurança: {exc}",
                        stage="Preparando a pasta local de backups",
                    ) from exc
                local_real = Path(os.path.realpath(local_dir))
                for root in plan.roots:
                    if is_within(local_real, root):
                        raise OperationError(
                            "A pasta local de backups está dentro de um "
                            "save_root. O snapshot de segurança precisa ficar "
                            "fora dos diretórios do jogo. Escolha outra pasta "
                            "para o programa ou defina "
                            "SAVE_MANAGER_BACKUPS_DIR.",
                            stage="Preparando a pasta local de backups",
                        )
                safety_root = local_dir / "safety"

                self.temp_root.mkdir(parents=True, exist_ok=True)
                temp_work = self.temp_root / (
                    f"load-{game.id}-{uuid.uuid4().hex}"
                )
                temp_work.mkdir(parents=True, exist_ok=False)
                ensure_free_space(
                    temp_work,
                    max(version.size, 0) + 64 * 1024 * 1024,
                    "para baixar o backup",
                )

                step("ETAPA 1 — Baixando o backup")
                zip_path = temp_work / version.filename
                self.cloud.download_backup(
                    game, version.filename, zip_path
                )
                if version.size > 0 and zip_path.stat().st_size != version.size:
                    raise OperationError(
                        "O tamanho do backup baixado não corresponde ao "
                        "index.json."
                    )
                validation = validate_zip(
                    zip_path, expected_sha256=version.sha256
                )
                available = set(validation.members)
                missing = [
                    member
                    for member, _target in plan.restore_entries
                    if member not in available
                ]
                if missing:
                    raise OperationError(
                        "O backup não contém os arquivos exigidos pelo "
                        f"plano de LOAD: {', '.join(missing[:5])}"
                    )
                if version.members and set(validation.members) != set(
                    version.members
                ):
                    raise OperationError(
                        "Os arquivos do backup baixado não correspondem à "
                        "lista registrada no índice do Google Drive."
                    )

                step("ETAPA 2 — Criando o snapshot local de segurança")
                snapshot_files = [*plan.purge_files]
                snapshot_files.extend(
                    target
                    for _member, target in plan.restore_entries
                    if target.exists()
                )
                snapshot = create_snapshot(
                    game_id=game.id,
                    operation_id=operation_id,
                    files=snapshot_files,
                    directories=plan.purge_dirs,
                    roots=plan.roots,
                    snapshots_root=safety_root,
                    game_manager=self.gm,
                )

                step("ETAPA 3 — Excluindo os caminhos do purge")
                modifications_started = True
                deleted = 0
                for path in plan.purge_files:
                    self._delete_file(path, plan.roots)
                    deleted += 1
                for directory in plan.purge_dirs:
                    self._remove_directory(directory, plan.roots)

                step("ETAPA 4 — Restaurando os arquivos")
                expected: dict[Path, tuple[str, int]] = {}
                restored = 0
                with zipfile.ZipFile(zip_path) as archive:
                    raw_by_member = {
                        validate_relative_member(
                            info.filename, "membro do ZIP"
                        ): info.filename
                        for info in archive.infolist()
                        if not info.is_dir()
                    }
                    for member, target in plan.restore_entries:
                        self._validate_target(target, plan.roots)
                        created_dirs.extend(
                            ensure_target_parent(target, plan.roots)
                        )
                        raw_member = raw_by_member[member]
                        digest = extract_member(archive, raw_member, target)
                        expected[target] = (
                            digest,
                            archive.getinfo(raw_member).file_size,
                        )
                        restored += 1
                        report(
                            f"Restaurando arquivos ({restored}/"
                            f"{len(plan.restore_entries)})"
                        )

                step("ETAPA 5 — Verificando o resultado final")
                errors: list[str] = []
                for target, (digest, size) in expected.items():
                    if not target.is_file():
                        errors.append(f"arquivo ausente: {target}")
                    elif target.stat().st_size != size:
                        errors.append(f"tamanho incorreto: {target}")
                    elif sha256_file(target) != digest:
                        errors.append(f"hash incorreto: {target}")
                restored_keys = {
                    os.path.normcase(os.path.realpath(target))
                    for _member, target in plan.restore_entries
                }
                for path in plan.purge_files:
                    key = os.path.normcase(os.path.realpath(path))
                    if key not in restored_keys and path.exists():
                        errors.append(f"arquivo do purge ainda existe: {path}")
                if errors:
                    raise OperationError(
                        "A verificação final encontrou problemas: "
                        + "; ".join(errors[:5]),
                        stage="Verificação final",
                        log=log,
                    )

                step("LOAD concluído")
                self.gm.finish_operation(
                    operation_id,
                    STATUS_SUCCESS,
                    stage="Concluído",
                    detail=(
                        f"{version.filename} · {restored} arquivo(s) "
                        f"restaurado(s) · {deleted} apagado(s)"
                    ),
                )
                return LoadResult(
                    version=version,
                    plan=plan,
                    snapshot_path=snapshot.path,
                    files_restored=restored,
                    files_deleted=deleted,
                )

            except Exception as exc:
                rolled_back: bool | None = None
                rollback_log: list[str] = []
                if modifications_started and snapshot is not None:
                    report("Falha detectada. Recuperando o estado anterior…")
                    rolled_back = self._rollback(
                        plan, snapshot, created_dirs, rollback_log
                    )
                    log.extend(rollback_log)

                operation_error = self._as_operation_error(
                    exc,
                    stage=stage,
                    log=log,
                    rolled_back=rolled_back,
                )
                if operation_id is not None:
                    status = (
                        STATUS_ROLLED_BACK
                        if rolled_back is True
                        else STATUS_FAILED
                    )
                    self.gm.finish_operation(
                        operation_id,
                        status,
                        stage=stage,
                        error=operation_error.formatted_log(),
                    )
                raise operation_error from exc
            finally:
                if temp_work is not None:
                    shutil.rmtree(temp_work, ignore_errors=True)

    # -- etapas auxiliares ---------------------------------------------

    @staticmethod
    def _delete_file(path: Path, roots: Iterable[Path]) -> None:
        if path.is_symlink():
            raise PathSecurityError(
                f"O purge não pode remover links simbólicos: {path}"
            )
        ensure_within(Path(os.path.realpath(path)), roots)
        try:
            path.unlink()
        except FileNotFoundError:
            return

    @staticmethod
    def _remove_directory(path: Path, roots: Iterable[Path]) -> None:
        ensure_within(Path(os.path.realpath(path)), roots)
        try:
            path.rmdir()
        except FileNotFoundError:
            return
        except OSError:
            # O diretório pode ter recebido arquivos novos; nunca apaga
            # conteúdo que não estava no plano.
            return

    @staticmethod
    def _validate_target(target: Path, roots: Iterable[Path]) -> None:
        if target.is_symlink():
            raise PathSecurityError(
                f"O destino da restauração virou um link simbólico: {target}"
            )
        ensure_within(Path(os.path.realpath(target)), roots)

    def _rollback(
        self,
        plan: LoadPlan,
        snapshot: Snapshot,
        created_dirs: list[Path],
        log: list[str],
    ) -> bool:
        try:
            targets = [
                target for _member, target in plan.restore_entries
            ]
            remove_created_files(targets, snapshot)
            restored = restore_snapshot(snapshot)
            log.append(
                f"Rollback recuperou {len(restored)} arquivo(s) do snapshot."
            )
            for directory in sorted(
                set(created_dirs), key=lambda item: len(item.parts), reverse=True
            ):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            return True
        except Exception as exc:
            log.append(f"Falha no rollback: {exc}")
            log.append(
                "O snapshot de segurança foi preservado em "
                f"{snapshot.path}."
            )
            return False

    @staticmethod
    def _as_operation_error(
        exc: BaseException,
        *,
        stage: str,
        log: list[str],
        rolled_back: bool | None,
    ) -> OperationError:
        if isinstance(exc, OperationError):
            merged = [*log, *exc.log]
            return OperationError(
                str(exc),
                stage=exc.stage or stage,
                log=merged,
                rolled_back=(
                    exc.rolled_back
                    if exc.rolled_back is not None
                    else rolled_back
                ),
            )
        if isinstance(exc, SaveManagerError):
            return OperationError(
                str(exc), stage=stage, log=log, rolled_back=rolled_back
            )
        if isinstance(exc, (ValueError, OSError)):
            return OperationError(
                str(exc) or type(exc).__name__,
                stage=stage,
                log=[*log, f"Tipo do erro: {type(exc).__name__}"],
                rolled_back=rolled_back,
            )
        return OperationError(
            "Falha inesperada durante o LOAD.",
            stage=stage,
            log=[*log, f"Tipo do erro: {type(exc).__name__}"],
            rolled_back=rolled_back,
        )
