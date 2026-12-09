"""Política de retenção do Recovery: no máximo dez versões por jogo."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from core.cloud_service import CloudService
from cloud.manifest import VersionInfo
from database.models import Game

RETENTION_LIMIT = 10


@dataclass(frozen=True)
class RetentionResult:
    versions: tuple[VersionInfo, ...]
    warnings: tuple[str, ...]


class RecoveryManager:
    """Remove versões antigas somente depois que o novo backup foi validado."""

    def __init__(
        self,
        cloud: CloudService,
        limit: int = RETENTION_LIMIT,
    ) -> None:
        self.cloud = cloud
        self.limit = limit

    def apply_retention(
        self,
        game: Game,
        versions: Iterable[VersionInfo],
    ) -> RetentionResult:
        ordered = sorted(versions, key=lambda item: item.sort_key)
        if len(ordered) <= self.limit:
            return RetentionResult(tuple(ordered), ())

        excess = ordered[: len(ordered) - self.limit]
        kept = ordered[len(ordered) - self.limit :]
        warnings: list[str] = []

        for version in excess:
            try:
                self.cloud.delete_backup(game, version.filename)
            except Exception as exc:
                warnings.append(
                    f"Não foi possível remover {version.filename}: {exc}"
                )
                kept.append(version)

        kept.sort(key=lambda item: item.sort_key)
        try:
            self.cloud.write_index(game, kept)
        except Exception as exc:
            warnings.append(
                "O índice não pôde ser atualizado após a retenção; "
                "ele será reconstruído a partir do Recovery."
            )
            try:
                kept = self.cloud.rebuild_index(game)
            except Exception as rebuild_exc:
                warnings.append(
                    "Também não foi possível reconstruir o índice: "
                    f"{rebuild_exc}"
                )

        return RetentionResult(tuple(kept), tuple(warnings))
