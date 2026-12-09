"""Fluxo SAVE: coleta, ZIP, SHA-256, upload validado e retenção."""

from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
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
from core.operation_lock import OperationLock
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
            try:
                operation_id = self.gm.start_operation(
                    game.id, OPERATION_SAVE, stage=stage
                )
                step("Verificando configuração e diretórios base")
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
                )
                updated_versions = sorted(
                    [*versions, new_version], key=lambda item: item.sort_key
                )

                step("Atualizando index.json")
                updated_versions = self.cloud.write_index(
                    game, updated_versions
                )
                index_updated = True

                step("Aplicando retenção de dez versões")
                retention = self.recovery.apply_retention(
                    game, updated_versions
                )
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
                    warnings=retention.warnings,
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
