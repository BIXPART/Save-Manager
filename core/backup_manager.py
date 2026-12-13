"""Fluxo SAVE: coleta, ZIP, SHA-256, upload validado e retenção."""

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cloud.manifest import VersionInfo, backup_name, utc_now
from core import app_paths
from core.cloud_service import CloudService
from core.errors import (
    OperationError,
    SaveManagerError,
)
from core.file_manager import (
    collect_files,
    create_zip,
    ensure_free_space,
    validate_zip,
)
from core.local_backup_manager import store_local_backup
from core.operation_lock import OperationLock
from core.path_safety import is_within, resolve_path
from core.platform_utils import current_os_name
from core.recovery_manager import RecoveryManager
from database.models import OPERATION_SAVE, STATUS_FAILED, STATUS_SUCCESS

Progress = Callable[[str], None]


@dataclass(frozen=True)
class SaveResult:
    version: VersionInfo
    versions: tuple[VersionInfo, ...]
    warnings: tuple[str, ...]


class BackupManager:
    """Executa o SAVE manual de um jogo."""

    def __init__(
        self,
        game_manager,
        cloud: CloudService,
        *,
        temp_root: str | Path | None = None,
        locks_dir: str | Path | None = None,
        recovery: RecoveryManager | None = None,
    ) -> None:
        self.gm = game_manager
        self.cloud = cloud
        self.temp_root = Path(temp_root or app_paths.temp_dir())
        self.locks_dir = Path(locks_dir or app_paths.locks_dir())
        self.recovery = recovery or RecoveryManager(cloud)

    def save(
        self, game, progress: Progress | None = None
    ) -> SaveResult:
        report = progress or (lambda _message: None)
        rules = game.rules_for(current_os_name())
        if not rules.save_roots:
            raise OperationError(
                "Configure os diretórios base (save_roots) para este "
                "sistema operacional antes de usar o SAVE.",
                stage="Verificando configuração",
                log=["A configuração do jogo está incompleta."],
            )
        if not rules.include:
            raise OperationError(
                "Configure pelo menos um arquivo ou pasta em include antes "
                "de usar o SAVE.",
                stage="Verificando configuração",
                log=["A configuração do jogo está incompleta."],
            )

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
            uploaded_id: str | None = None
            index_updated = False
            local_dir: Path | None = None
            local_error: str | None = None
            try:
                operation_id = self.gm.start_operation(
                    game.id, OPERATION_SAVE, stage=stage
                )
                step("Verificando configuração e diretórios base")
                step("Preparando a pasta local de backups")
                try:
                    local_dir = self.gm.ensure_local_backup_dir(game)
                    local_real = Path(os.path.realpath(local_dir))
                    for root in rules.save_roots:
                        try:
                            root_real = resolve_path(root)
                        except Exception:
                            continue
                        if is_within(local_real, root_real):
                            raise OperationError(
                                "A pasta local de backups está dentro de um "
                                "save_root. Isso poderia incluir os próprios "
                                "backups no ZIP. Escolha outra pasta para o "
                                "programa ou defina "
                                "SAVE_MANAGER_BACKUPS_DIR.",
                                stage="Preparando a pasta local de backups",
                            )
                except OperationError:
                    raise
                except Exception as exc:
                    local_dir = None
                    local_error = str(exc) or type(exc).__name__

                step("Coletando arquivos de save")
                files = collect_files(rules)
                total_size = sum(item.size for item in files)
                log.append(
                    f"{len(files)} arquivo(s), {total_size} byte(s)."
                )

                self.temp_root.mkdir(parents=True, exist_ok=True)
                temp_work = self.temp_root / (
                    f"save-{game.id}-{uuid.uuid4().hex}"
                )
                temp_work.mkdir(parents=True, exist_ok=False)
                ensure_free_space(
                    temp_work,
                    total_size * 2 + 64 * 1024 * 1024,
                    "para preparar e compactar o backup",
                )

                step("Criando snapshot consistente e compactando ZIP")
                zip_result = create_zip(
                    files,
                    temp_work / "backup.zip",
                    temp_work / "staging",
                    progress=report,
                )
                step("Validando estrutura e integridade do ZIP")
                validate_zip(
                    zip_result.path, expected_sha256=zip_result.sha256
                )

                step("Consultando as versões no Google Drive")
                versions = self.cloud.list_versions(game)
                next_version = max(
                    (item.version for item in versions), default=0
                ) + 1
                filename = backup_name(next_version)
                created_at = utc_now()

                step("Sincronizando game.json com o Google Drive")
                self.cloud.sync_manifest(game)

                step(f"Enviando {filename} para o Google Drive")
                item = self.cloud.upload_backup(
                    game,
                    zip_result.path,
                    version=next_version,
                    sha256=zip_result.sha256,
                    created_at=created_at,
                )
                uploaded_id = item.id

                step("Verificando o upload no Google Drive")
                if int(item.size) != zip_result.size:
                    raise OperationError(
                        "O tamanho do arquivo no Drive não corresponde ao "
                        "ZIP local."
                    )
                if item.md5 and item.md5.lower() != zip_result.md5.lower():
                    raise OperationError(
                        "O MD5 retornado pelo Drive não corresponde ao "
                        "arquivo local."
                    )
                remote_sha = str(
                    item.app_properties.get("sha256", "")
                ).lower()
                if remote_sha and remote_sha != zip_result.sha256.lower():
                    raise OperationError(
                        "O SHA-256 registrado no Drive não corresponde ao "
                        "pacote enviado."
                    )

                new_version = VersionInfo(
                    version=next_version,
                    filename=filename,
                    size=zip_result.size,
                    sha256=zip_result.sha256,
                    created_at=created_at,
                    app_version=self.cloud.app_version,
                    members=tuple(zip_result.members),
                )
                updated_versions = sorted(
                    [*versions, new_version], key=lambda item: item.sort_key
                )

                step("Atualizando index.json")
                updated_versions = self.cloud.write_index(
                    game, updated_versions
                )
                index_updated = True

                warnings: list[str] = []
                if local_error:
                    warnings.append(
                        "O backup foi validado no Google Drive, mas a pasta "
                        f"local de backups não foi preparada: {local_error}"
                    )
                elif local_dir is not None:
                    step("Copiando o backup validado para a pasta local")
                    try:
                        local_result = store_local_backup(
                            local_dir / "saves",
                            zip_result.path,
                            new_version,
                            zip_result.sha256,
                            retention_limit=getattr(
                                game, "retention_limit", 10
                            ),
                        )
                        warnings.extend(local_result.warnings)
                    except Exception as exc:
                        warnings.append(
                            "O backup foi validado no Google Drive, mas não "
                            "foi possível copiá-lo para a pasta local: "
                            f"{exc}"
                        )

                step("Aplicando a retenção de backups do jogo")
                retention = self.recovery.apply_retention(
                    game, updated_versions
                )
                warnings.extend(retention.warnings)
                self.gm.replace_version_cache(game.id, retention.versions)

                step("SAVE concluído")
                detail = (
                    f"{filename} · {zip_result.sha256[:12]} · "
                    f"{zip_result.size} byte(s)"
                )
                self.gm.finish_operation(
                    operation_id,
                    STATUS_SUCCESS,
                    stage="Concluído",
                    detail=detail,
                )
                return SaveResult(
                    version=new_version,
                    versions=retention.versions,
                    warnings=tuple(warnings),
                )

            except Exception as exc:
                if uploaded_id is not None and not index_updated:
                    try:
                        self.cloud.repository.client.delete_file(uploaded_id)
                        log.append(
                            "O arquivo parcial foi removido do Drive."
                        )
                    except Exception as cleanup_error:
                        log.append(
                            "Não foi possível remover o arquivo parcial do "
                            f"Drive ({uploaded_id}): {cleanup_error}"
                        )

                operation_error = self._as_operation_error(
                    exc, stage=stage, log=log
                )
                if operation_id is not None:
                    self.gm.finish_operation(
                        operation_id,
                        STATUS_FAILED,
                        stage=stage,
                        error=operation_error.formatted_log(),
                    )
                raise operation_error from exc
            finally:
                if temp_work is not None:
                    shutil.rmtree(temp_work, ignore_errors=True)

    @staticmethod
    def _as_operation_error(
        exc: BaseException, *, stage: str, log: list[str]
    ) -> OperationError:
        if isinstance(exc, OperationError):
            merged = [*log, *exc.log]
            return OperationError(
                str(exc),
                stage=exc.stage or stage,
                log=merged,
                rolled_back=exc.rolled_back,
            )
        if isinstance(exc, SaveManagerError):
            return OperationError(str(exc), stage=stage, log=log)
        if isinstance(exc, (ValueError, OSError)):
            return OperationError(
                str(exc) or type(exc).__name__,
                stage=stage,
                log=[*log, f"Tipo do erro: {type(exc).__name__}"],
            )
        return OperationError(
            "Falha inesperada durante o SAVE. Nenhum backup anterior foi "
            "removido.",
            stage=stage,
            log=[*log, f"Tipo do erro: {type(exc).__name__}"],
        )
