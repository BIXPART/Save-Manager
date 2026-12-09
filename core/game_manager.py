"""Cadastro e configuração individual dos jogos."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from core import app_paths
from core.path_safety import (
    validate_configured_path,
    validate_relative_member,
)
from database.database import Database
from database.models import (
    OPERATION_CONFIG,
    OPERATION_LOAD,
    OPERATION_SAVE,
    STATUS_SUCCESS,
    SUPPORTED_OS,
    Game,
    OSRules,
    RestoreEntry,
)

_ICON_SUFFIXES = {".png", ".svg", ".ico"}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _validate_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("O nome do jogo é obrigatório.")
    name = name.strip()
    if len(name) > 200:
        raise ValueError("O nome do jogo deve ter no máximo 200 caracteres.")
    return name


def _normalize_rules(rules: OSRules) -> OSRules:
    if not isinstance(rules, OSRules):
        raise ValueError("As regras devem ser do tipo OSRules.")
    return OSRules(
        save_roots=tuple(
            validate_configured_path(root, "save_root")
            for root in rules.save_roots
        ),
        include=tuple(
            validate_relative_member(item, "include") for item in rules.include
        ),
        purge=tuple(
            validate_relative_member(item, "purge") for item in rules.purge
        ),
        restore_map=tuple(
            RestoreEntry(
                member=validate_relative_member(
                    entry.member, "membro do ZIP"
                ),
                target=validate_configured_path(
                    entry.target, "destino da restauração"
                ),
            )
            for entry in rules.restore_map
        ),
    )


def _rules_from_row(row: Any) -> OSRules:
    return OSRules(
        save_roots=tuple(json.loads(row["save_roots"])),
        include=tuple(json.loads(row["include"])),
        purge=tuple(json.loads(row["purge"])),
        restore_map=tuple(
            RestoreEntry.from_dict(entry)
            for entry in json.loads(row["restore_map"])
        ),
    )


class GameManager:
    """CRUD do cadastro de jogos e das regras por sistema operacional."""

    def __init__(
        self, database: Database, icons_dir: str | Path | None = None
    ) -> None:
        self.db = database
        self.db.migrate()
        self.icons_dir = (
            Path(icons_dir) if icons_dir is not None else app_paths.icons_dir()
        )

    # -- leitura -------------------------------------------------------

    def get_game(self, game_id: str) -> Game | None:
        connection = self.db.connection
        row = connection.execute(
            "SELECT * FROM games WHERE id = ?", (game_id,)
        ).fetchone()
        if row is None:
            return None

        rules = {
            rule["os_name"]: _rules_from_row(rule)
            for rule in connection.execute(
                "SELECT * FROM game_os_rules WHERE game_id = ?", (game_id,)
            )
        }
        return Game(
            id=row["id"],
            name=row["name"],
            icon_path=row["icon_path"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            rules=rules,
        )

    def list_games(self) -> list[Game]:
        connection = self.db.connection
        rows = connection.execute(
            "SELECT id FROM games ORDER BY name COLLATE NOCASE, id"
        ).fetchall()
        games: list[Game] = []
        for row in rows:
            game = self.get_game(row["id"])
            if game is not None:
                games.append(game)
        return games

    def icon_file(self, game: Game) -> Path | None:
        if not game.icon_path:
            return None
        return self.icons_dir / game.icon_path

    def list_operations(self, game_id: str) -> list[Any]:
        return list(
            self.db.connection.execute(
                "SELECT * FROM operations WHERE game_id = ? "
                "ORDER BY started_at, id",
                (game_id,),
            )
        )

    def latest_cloud_backup(self, game_id: str) -> str | None:
        row = self.db.connection.execute(
            "SELECT MAX(created_at) AS latest FROM version_cache "
            "WHERE game_id = ?",
            (game_id,),
        ).fetchone()
        return row["latest"]

    def last_local_record(self, game_id: str) -> str | None:
        row = self.db.connection.execute(
            "SELECT MAX(COALESCE(finished_at, started_at)) AS latest "
            "FROM operations "
            "WHERE game_id = ? AND kind IN (?, ?) AND status = ?",
            (game_id, OPERATION_SAVE, OPERATION_LOAD, STATUS_SUCCESS),
        ).fetchone()
        return row["latest"]

    # -- escrita -------------------------------------------------------

    def create_game(
        self,
        name: str,
        rules: Mapping[str, OSRules] | None = None,
        icon_source: str | Path | None = None,
    ) -> Game:
        valid_name = _validate_name(name)
        normalized = self._normalize_rules_map(rules)
        game_id = str(uuid.uuid4())
        now = _utc_now()

        icon_path = None
        if icon_source is not None:
            icon_path = self._copy_icon(game_id, icon_source)

        try:
            with self.db.transaction() as connection:
                connection.execute(
                    "INSERT INTO games "
                    "(id, name, icon_path, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (game_id, valid_name, icon_path, now, now),
                )
                for os_name in SUPPORTED_OS:
                    self._upsert_rules(
                        connection,
                        game_id,
                        os_name,
                        normalized.get(os_name, OSRules()),
                    )
        except BaseException:
            if icon_path:
                (self.icons_dir / icon_path).unlink(missing_ok=True)
            raise

        game = self.get_game(game_id)
        assert game is not None
        return game

    def update_game(
        self,
        game_id: str,
        *,
        name: str | None = None,
        rules: Mapping[str, OSRules] | None = None,
        icon_source: str | Path | None = None,
    ) -> Game:
        current = self.get_game(game_id)
        if current is None:
            raise KeyError(f"Jogo não encontrado: {game_id}")
        if name is None and rules is None and icon_source is None:
            raise ValueError("Nenhuma alteração foi informada.")

        valid_name = _validate_name(name) if name is not None else current.name
        normalized = self._normalize_rules_map(rules) if rules is not None else {}

        if icon_source is not None:
            self._apply_icon(game_id, icon_source)

        with self.db.transaction() as connection:
            now = _utc_now()
            connection.execute(
                "UPDATE games SET name = ?, updated_at = ? WHERE id = ?",
                (valid_name, now, game_id),
            )
            for os_name, os_rules in normalized.items():
                self._upsert_rules(connection, game_id, os_name, os_rules)
            connection.execute(
                "INSERT INTO operations "
                "(game_id, kind, status, detail, started_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    game_id,
                    OPERATION_CONFIG,
                    STATUS_SUCCESS,
                    "Configuração atualizada",
                    now,
                    now,
                ),
            )

        updated = self.get_game(game_id)
        assert updated is not None
        return updated

    def set_icon(self, game_id: str, source: str | Path) -> str:
        filename = self._apply_icon(game_id, source)
        with self.db.transaction() as connection:
            now = _utc_now()
            connection.execute(
                "INSERT INTO operations "
                "(game_id, kind, status, detail, started_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    game_id,
                    OPERATION_CONFIG,
                    STATUS_SUCCESS,
                    "Ícone atualizado",
                    now,
                    now,
                ),
            )
        return filename

    def _apply_icon(self, game_id: str, source: str | Path) -> str:
        game = self.get_game(game_id)
        if game is None:
            raise KeyError(f"Jogo não encontrado: {game_id}")

        filename = self._copy_icon(game_id, source)
        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE games SET icon_path = ?, updated_at = ? WHERE id = ?",
                (filename, _utc_now(), game_id),
            )

        if game.icon_path and game.icon_path != filename:
            (self.icons_dir / game.icon_path).unlink(missing_ok=True)
        return filename

    def record_operation(
        self,
        game_id: str,
        kind: str,
        status: str,
        *,
        stage: str | None = None,
        detail: str | None = None,
        error: str | None = None,
        started_at: str | None = None,
        finished_at: str | None = None,
    ) -> int:
        now = _utc_now()
        with self.db.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO operations "
                "(game_id, kind, stage, status, detail, error, "
                "started_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    game_id,
                    kind,
                    stage,
                    status,
                    detail,
                    error,
                    started_at or now,
                    finished_at,
                ),
            )
        return int(cursor.lastrowid)

    # -- auxiliares ----------------------------------------------------

    @staticmethod
    def _normalize_rules_map(
        rules: Mapping[str, OSRules] | None,
    ) -> dict[str, OSRules]:
        normalized: dict[str, OSRules] = {}
        for os_name, os_rules in (rules or {}).items():
            if os_name not in SUPPORTED_OS:
                raise ValueError(
                    f"Sistema operacional não suportado: {os_name}"
                )
            normalized[os_name] = _normalize_rules(os_rules)
        return normalized

    @staticmethod
    def _upsert_rules(
        connection: Any,
        game_id: str,
        os_name: str,
        rules: OSRules,
    ) -> None:
        connection.execute(
            "INSERT INTO game_os_rules "
            "(game_id, os_name, save_roots, include, purge, restore_map) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (game_id, os_name) DO UPDATE SET "
            "save_roots = excluded.save_roots, "
            "include = excluded.include, "
            "purge = excluded.purge, "
            "restore_map = excluded.restore_map",
            (
                game_id,
                os_name,
                json.dumps(list(rules.save_roots), ensure_ascii=False),
                json.dumps(list(rules.include), ensure_ascii=False),
                json.dumps(list(rules.purge), ensure_ascii=False),
                json.dumps(
                    [entry.to_dict() for entry in rules.restore_map],
                    ensure_ascii=False,
                ),
            ),
        )

    def _copy_icon(self, game_id: str, source: str | Path) -> str:
        source_path = Path(source)
        if not source_path.is_file():
            raise ValueError(f"Ícone não encontrado: {source_path}")

        suffix = source_path.suffix.lower()
        if suffix not in _ICON_SUFFIXES:
            raise ValueError("O ícone deve ser PNG, SVG ou ICO.")

        self.icons_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{game_id}{suffix}"
        destination = self.icons_dir / filename
        temporary = destination.with_name(destination.name + ".tmp")
        shutil.copyfile(source_path, temporary)
        os.replace(temporary, destination)
        return filename
