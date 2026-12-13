"""Cadastro e configuração individual dos jogos."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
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
    OPERATION_IMPORT,
    OPERATION_LOAD,
    OPERATION_SAVE,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    SUPPORTED_OS,
    Game,
    OSRules,
    RestoreEntry,
    validate_retention_limit,
)

_ICON_SUFFIXES = {".png", ".svg", ".ico"}
_INVALID_COMPONENT = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _safe_folder_name(name: str) -> str:
    """Gera um componente de caminho válido no Linux e no Windows."""
    cleaned = _INVALID_COMPONENT.sub("_", name)
    cleaned = " ".join(cleaned.split()).strip(" .")
    if not cleaned:
        cleaned = "Jogo"
    if cleaned.split(".", 1)[0].upper() in _WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    cleaned = cleaned[:80].rstrip(" .")
    return cleaned or "Jogo"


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
        self,
        database: Database,
        icons_dir: str | Path | None = None,
        backups_dir: str | Path | None = None,
    ) -> None:
        self.db = database
        self.db.migrate()
        self.icons_dir = (
            Path(icons_dir) if icons_dir is not None else app_paths.icons_dir()
        )
        self.backups_dir = (
            Path(backups_dir)
            if backups_dir is not None
            else app_paths.backups_dir()
        )
        self._backup_dir_lock = threading.RLock()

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
            drive_folder_id=row["drive_folder_id"],
            drive_recovery_folder_id=row["drive_recovery_folder_id"],
            local_backup_dir=row["local_backup_dir"],
            retention_limit=(
                validate_retention_limit(int(row["retention_limit"]))
                if "retention_limit" in row.keys() and row["retention_limit"] is not None
                else 10
            ),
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

    # -- backups locais -------------------------------------------------

    def ensure_all_local_backup_dirs(self) -> list[Path]:
        """Cria as pastas locais de todos os jogos, inclusive os antigos."""
        paths: list[Path] = []
        errors: list[str] = []
        for game in self.list_games():
            try:
                paths.append(self.ensure_local_backup_dir(game))
            except Exception as exc:
                errors.append(f"{game.name}: {exc}")
        if errors:
            raise OSError(
                "Não foi possível preparar todas as pastas de backups:\n"
                + "\n".join(errors)
            )
        return paths

    def ensure_local_backup_dir(self, game: Game) -> Path:
        """Devolve a pasta local do jogo, criando-a e persistindo se preciso."""
        with self._backup_dir_lock:
            if game.local_backup_dir:
                relative = self._validate_local_backup_dir(
                    game.local_backup_dir
                )
                path = self.backups_dir / relative
                self._ensure_backup_structure(path)
                return path

            relative, path, created = self._prepare_local_backup_dir(
                game.id, game.name
            )
            try:
                with self.db.transaction() as connection:
                    connection.execute(
                        "UPDATE games SET local_backup_dir = ? WHERE id = ?",
                        (relative, game.id),
                    )
            except BaseException:
                if created:
                    shutil.rmtree(path, ignore_errors=True)
                raise
            return path

    def local_saves_dir(self, game: Game) -> Path:
        return self.ensure_local_backup_dir(game) / "saves"

    def local_safety_dir(self, game: Game) -> Path:
        return self.ensure_local_backup_dir(game) / "safety"

    @staticmethod
    def _validate_local_backup_dir(value: str) -> str:
        relative = Path(value)
        if (
            relative.is_absolute()
            or len(relative.parts) != 1
            or relative.name in ("", ".", "..")
        ):
            raise ValueError(
                "O caminho da pasta local de backups registrado é inválido."
            )
        return relative.name

    def _ensure_backup_structure(self, path: Path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            (path / "saves").mkdir(exist_ok=True)
            (path / "safety").mkdir(exist_ok=True)
        except OSError as exc:
            raise OSError(
                "Não foi possível criar a pasta local de backups em "
                f"{path}: {exc}. Instale o Save Manager em uma pasta com "
                "permissão de escrita ou defina a variável de ambiente "
                f"{app_paths.BACKUPS_DIR_ENV}."
            ) from exc

    def _prepare_local_backup_dir(
        self,
        game_id: str,
        name: str,
        existing_relative: str | None = None,
    ) -> tuple[str, Path, bool]:
        """Prepara a pasta do jogo e informa se ela foi criada agora."""
        with self._backup_dir_lock:
            if existing_relative:
                relative = self._validate_local_backup_dir(existing_relative)
                path = self.backups_dir / relative
                created = not path.exists()
                self._ensure_backup_structure(path)
                return relative, path, created

            try:
                self.backups_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise OSError(
                    "Não foi possível criar a pasta de backups em "
                    f"{self.backups_dir}: {exc}. Instale o Save Manager em "
                    "uma pasta com permissão de escrita ou defina a "
                    f"variável de ambiente {app_paths.BACKUPS_DIR_ENV}."
                ) from exc

            base = _safe_folder_name(name)
            suffix = game_id[:8]
            candidate = f"{base} [{suffix}]"
            counter = 2
            while True:
                relative = candidate
                path = self.backups_dir / relative
                try:
                    path.mkdir(parents=False, exist_ok=False)
                    break
                except FileExistsError:
                    candidate = f"{base} [{suffix}] ({counter})"
                    counter += 1
                    if counter > 1000:
                        raise OSError(
                            "Não foi possível escolher um nome único para a "
                            "pasta local de backups."
                        )
                except OSError as exc:
                    raise OSError(
                        "Não foi possível criar a pasta local de backups em "
                        f"{path}: {exc}. Instale o Save Manager em uma pasta "
                        "com permissão de escrita ou defina a variável de "
                        f"ambiente {app_paths.BACKUPS_DIR_ENV}."
                    ) from exc

            try:
                (path / "saves").mkdir()
                (path / "safety").mkdir()
            except OSError as exc:
                shutil.rmtree(path, ignore_errors=True)
                raise OSError(
                    "Não foi possível preparar a pasta local de backups em "
                    f"{path}: {exc}."
                ) from exc
            return relative, path, True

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
        retention_limit: int = 10,
    ) -> Game:
        retention_limit = validate_retention_limit(int(retention_limit))
        valid_name = _validate_name(name)
        normalized = self._normalize_rules_map(rules)
        game_id = str(uuid.uuid4())
        now = _utc_now()

        icon_path = None
        local_relative: str | None = None
        local_path: Path | None = None
        try:
            if icon_source is not None:
                icon_path = self._copy_icon(game_id, icon_source)

            local_relative, local_path, _created = (
                self._prepare_local_backup_dir(game_id, valid_name)
            )

            with self.db.transaction() as connection:
                connection.execute(
                    "INSERT INTO games "
                    "(id, name, icon_path, created_at, updated_at, "
                    "local_backup_dir, retention_limit) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        game_id,
                        valid_name,
                        icon_path,
                        now,
                        now,
                        local_relative,
                        retention_limit,
                    ),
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
            if local_path is not None:
                shutil.rmtree(local_path, ignore_errors=True)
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
        retention_limit: int | None = None,
    ) -> Game:
        current = self.get_game(game_id)
        if current is None:
            raise KeyError(f"Jogo não encontrado: {game_id}")
        if (
            name is None
            and rules is None
            and icon_source is None
            and retention_limit is None
        ):
            raise ValueError("Nenhuma alteração foi informada.")
        if retention_limit is not None:
            retention_limit = validate_retention_limit(int(retention_limit))

        valid_name = _validate_name(name) if name is not None else current.name
        normalized = self._normalize_rules_map(rules) if rules is not None else {}

        if icon_source is not None:
            self._apply_icon(game_id, icon_source)

        with self.db.transaction() as connection:
            now = _utc_now()
            connection.execute(
                "UPDATE games SET name = ?, updated_at = ?, "
                "retention_limit = COALESCE(?, retention_limit) "
                "WHERE id = ?",
                (valid_name, now, retention_limit, game_id),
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

    def start_operation(
        self,
        game_id: str,
        kind: str,
        *,
        stage: str | None = None,
        detail: str | None = None,
    ) -> int:
        """Registra o início de uma operação e devolve o identificador."""
        return self.record_operation(
            game_id,
            kind,
            STATUS_RUNNING,
            stage=stage,
            detail=detail,
        )

    def finish_operation(
        self,
        operation_id: int,
        status: str,
        *,
        stage: str | None = None,
        detail: str | None = None,
        error: str | None = None,
    ) -> None:
        """Conclui uma operação registrada, preservando o horário inicial."""
        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE operations SET status = ?, stage = COALESCE(?, stage), "
                "detail = COALESCE(?, detail), error = ?, finished_at = ? "
                "WHERE id = ?",
                (status, stage, detail, error, _utc_now(), operation_id),
            )

    def replace_version_cache(self, game_id: str, versions: Any) -> None:
        """Substitui o cache local pelo índice remoto informado."""
        with self.db.transaction() as connection:
            connection.execute(
                "DELETE FROM version_cache WHERE game_id = ?", (game_id,)
            )
            for version in versions:
                connection.execute(
                    "INSERT INTO version_cache "
                    "(game_id, version, filename, size, sha256, created_at, "
                    "app_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        game_id,
                        int(version.version),
                        str(version.filename),
                        int(version.size),
                        str(version.sha256),
                        str(version.created_at),
                        str(version.app_version),
                    ),
                )

    def get_drive_folders(self, game_id: str) -> tuple[str | None, str | None]:
        row = self.db.connection.execute(
            "SELECT drive_folder_id, drive_recovery_folder_id "
            "FROM games WHERE id = ?",
            (game_id,),
        ).fetchone()
        if row is None:
            return None, None
        return row["drive_folder_id"], row["drive_recovery_folder_id"]

    def set_drive_folders(
        self,
        game_id: str,
        folder_id: str | None,
        recovery_id: str | None,
    ) -> None:
        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE games SET drive_folder_id = ?, "
                "drive_recovery_folder_id = ? WHERE id = ?",
                (folder_id, recovery_id, game_id),
            )

    def record_snapshot(
        self,
        game_id: str,
        operation_id: int | None,
        path: str | Path,
        sha256: str | None,
    ) -> int:
        with self.db.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO snapshots "
                "(game_id, operation_id, path, sha256, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    game_id,
                    operation_id,
                    str(path),
                    sha256,
                    _utc_now(),
                ),
            )
        return int(cursor.lastrowid)

    def import_manifest(self, manifest: Any) -> tuple[Game, bool]:
        """Importa um ``game.json`` do Drive, criando ou atualizando o jogo.

        Devolve ``(jogo, criado)``. O UUID do manifesto é preservado.
        """
        game_id = str(manifest.game_id)
        existing = self.get_game(game_id)
        valid_name = _validate_name(str(manifest.name))
        retention_limit = validate_retention_limit(
            int(getattr(manifest, "retention_limit", 10))
        )
        normalized = self._normalize_rules_map(dict(manifest.rules))
        if existing is not None:
            # Regras locais de um sistema operacional não são apagadas por
            # um game.json que não traz regras para ele (ex.: backup feito
            # no Windows importado num PC Linux, e vice-versa).
            for os_name in SUPPORTED_OS:
                incoming = normalized.get(os_name, OSRules())
                if incoming == OSRules():
                    local = existing.rules.get(os_name, OSRules())
                    if local != OSRules():
                        normalized[os_name] = local
        now = _utc_now()

        icon_filename: str | None = None
        if manifest.icon is not None:
            icon_suffix = Path(manifest.icon.filename).suffix.lower()
            if icon_suffix not in _ICON_SUFFIXES:
                raise ValueError("O ícone do manifesto deve ser PNG, SVG ou ICO.")
            if len(manifest.icon.data) > 5 * 1024 * 1024:
                raise ValueError("O ícone do manifesto excede 5 MB.")
            icon_filename = f"{game_id}{icon_suffix}"
            self._write_icon_bytes(icon_filename, manifest.icon.data)

        old_icon = existing.icon_path if existing is not None else None
        local_relative: str | None = None
        local_path: Path | None = None
        local_created = False
        try:
            local_relative, local_path, local_created = (
                self._prepare_local_backup_dir(
                    game_id,
                    valid_name,
                    existing.local_backup_dir if existing is not None else None,
                )
            )
            with self.db.transaction() as connection:
                if existing is None:
                    connection.execute(
                        "INSERT INTO games "
                        "(id, name, icon_path, created_at, updated_at, "
                        "local_backup_dir, retention_limit) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            game_id,
                            valid_name,
                            icon_filename,
                            now,
                            now,
                            local_relative,
                            retention_limit,
                        ),
                    )
                else:
                    connection.execute(
                        "UPDATE games SET name = ?, icon_path = ?, "
                        "updated_at = ?, local_backup_dir = ?, "
                        "retention_limit = ? WHERE id = ?",
                        (
                            valid_name,
                            icon_filename or existing.icon_path,
                            now,
                            local_relative,
                            retention_limit,
                            game_id,
                        ),
                    )
                for os_name in SUPPORTED_OS:
                    self._upsert_rules(
                        connection,
                        game_id,
                        os_name,
                        normalized.get(os_name, OSRules()),
                    )
                connection.execute(
                    "INSERT INTO operations "
                    "(game_id, kind, status, detail, started_at, finished_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        game_id,
                        OPERATION_IMPORT,
                        STATUS_SUCCESS,
                        "Jogo importado do Google Drive",
                        now,
                        now,
                    ),
                )
        except BaseException:
            if icon_filename and (old_icon != icon_filename):
                (self.icons_dir / icon_filename).unlink(missing_ok=True)
            if local_created and local_path is not None:
                shutil.rmtree(local_path, ignore_errors=True)
            raise

        if old_icon and old_icon != icon_filename:
            (self.icons_dir / old_icon).unlink(missing_ok=True)

        game = self.get_game(game_id)
        assert game is not None
        return game, existing is None

    def _write_icon_bytes(self, filename: str, data: bytes) -> None:
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        destination = self.icons_dir / filename
        temporary = destination.with_name(destination.name + ".tmp")
        temporary.write_bytes(data)
        os.replace(temporary, destination)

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
