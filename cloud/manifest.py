"""Leitura e escrita dos metadados portáteis do Google Drive.

``game.json`` guarda nome, ícone e regras por sistema operacional.
``index.json`` guarda a lista de versões do Recovery, incluindo os membros
do ZIP de cada versão para que o LOAD restaure cada arquivo no mesmo caminho
relativo ao ``save_root`` sem um mapa manual de destinos. Os dois arquivos são
a fonte da verdade remota; o SQLite apenas mantém cache e histórico local.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Mapping

from core.errors import ManifestError
from core.path_safety import PathSecurityError, validate_relative_member
from database.models import (
    RETENTION_DEFAULT,
    RETENTION_MAX,
    RETENTION_MIN,
    SUPPORTED_OS,
    OSRules,
    validate_retention_limit,
)

GAME_SCHEMA_VERSION = 1
INDEX_SCHEMA_VERSION = 1
GAME_MANIFEST_NAME = "game.json"
INDEX_NAME = "index.json"

_BACKUP_NAME = re.compile(r"^backup_(\d{4,})\.zip$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ICON_SUFFIXES = {".png", ".svg", ".ico"}


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_backup_name(name: str) -> int | None:
    """Extrai o número da versão de ``backup_NNNN.zip``."""
    match = _BACKUP_NAME.match(name)
    if not match:
        return None
    return int(match.group(1))


def backup_name(version: int) -> str:
    return f"backup_{int(version):04d}.zip"


def _require_dict(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ManifestError(f"{field} deve ser um objeto JSON.")
    return value


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{field} deve ser um texto não vazio.")
    return value.strip()


def _require_sha256(value: Any, field: str) -> str:
    text = _require_text(value, field).lower()
    if not _SHA256.match(text):
        raise ManifestError(f"{field} deve ser um SHA-256 hexadecimal.")
    return text


@dataclass(frozen=True)
class IconPayload:
    filename: str
    data: bytes

    @property
    def media_type(self) -> str:
        suffix = "." + self.filename.rsplit(".", 1)[-1].lower()
        return {
            ".png": "image/png",
            ".svg": "image/svg+xml",
            ".ico": "image/vnd.microsoft.icon",
        }.get(suffix, "application/octet-stream")

    def to_dict(self) -> dict[str, str]:
        return {
            "filename": self.filename,
            "encoding": "base64",
            "data": base64.b64encode(self.data).decode("ascii"),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "IconPayload":
        data = _require_dict(raw, "icon")
        filename = _require_text(data.get("filename"), "icon.filename")
        suffix = "." + filename.rsplit(".", 1)[-1].lower()
        if suffix not in _ICON_SUFFIXES:
            raise ManifestError("icon.filename deve ser PNG, SVG ou ICO.")
        if data.get("encoding") != "base64":
            raise ManifestError("icon.encoding deve ser 'base64'.")
        try:
            content = base64.b64decode(
                _require_text(data.get("data"), "icon.data"), validate=True
            )
        except (binascii.Error, ValueError) as exc:
            raise ManifestError("icon.data não é base64 válido.") from exc
        if not content:
            raise ManifestError("icon.data não pode ser vazio.")
        return cls(filename=filename, data=content)


@dataclass(frozen=True)
class GameManifest:
    game_id: str
    name: str
    rules: Mapping[str, OSRules]
    updated_at: str
    icon: IconPayload | None = None
    retention_limit: int = RETENTION_DEFAULT
    schema_version: int = GAME_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.game_id,
            "name": self.name,
            "updated_at": self.updated_at,
            "retention_limit": self.retention_limit,
            "icon": self.icon.to_dict() if self.icon else None,
            "rules": {
                os_name: rules.to_dict()
                for os_name, rules in self.rules.items()
            },
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, raw: Any) -> "GameManifest":
        data = _require_dict(raw, "game.json")
        schema_version = data.get("schema_version", GAME_SCHEMA_VERSION)
        if schema_version != GAME_SCHEMA_VERSION:
            raise ManifestError(
                f"schema_version não suportada: {schema_version!r}."
            )
        game_id = _require_text(data.get("id"), "id")
        name = _require_text(data.get("name"), "name")
        updated_at = _require_text(data.get("updated_at"), "updated_at")

        rules_raw = _require_dict(data.get("rules"), "rules")
        rules: dict[str, OSRules] = {}
        for os_name, value in rules_raw.items():
            if os_name not in SUPPORTED_OS:
                raise ManifestError(
                    f"Sistema operacional desconhecido em game.json: {os_name!r}."
                )
            rules[os_name] = OSRules.from_dict(_require_dict(value, "rules"))
        if not rules:
            raise ManifestError("game.json não contém regras.")

        retention_raw = data.get("retention_limit", RETENTION_DEFAULT)
        try:
            retention_limit = validate_retention_limit(int(retention_raw))
        except (TypeError, ValueError) as exc:
            raise ManifestError(
                f"retention_limit deve ficar entre {RETENTION_MIN} e "
                f"{RETENTION_MAX}: {retention_raw!r}."
            ) from exc

        icon = data.get("icon")
        return cls(
            game_id=game_id,
            name=name,
            rules=rules,
            updated_at=updated_at,
            icon=IconPayload.from_dict(icon) if icon is not None else None,
            retention_limit=retention_limit,
            schema_version=schema_version,
        )

    @classmethod
    def from_json(cls, raw: str | bytes) -> "GameManifest":
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ManifestError("game.json não é JSON válido.") from exc
        return cls.from_dict(data)


@dataclass(frozen=True)
class VersionInfo:
    version: int
    filename: str
    size: int
    sha256: str
    created_at: str
    app_version: str
    file_id: str | None = None
    members: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "version": self.version,
            "filename": self.filename,
            "size": self.size,
            "sha256": self.sha256,
            "created_at": self.created_at,
            "app_version": self.app_version,
        }
        if self.members:
            data["members"] = list(self.members)
        return data

    @classmethod
    def from_dict(cls, raw: Any) -> "VersionInfo":
        data = _require_dict(raw, "versão")
        try:
            version = int(data.get("version"))
        except (TypeError, ValueError) as exc:
            raise ManifestError("version deve ser um inteiro.") from exc
        if version < 1:
            raise ManifestError("version deve ser positiva.")

        filename = _require_text(data.get("filename"), "filename")
        if filename != backup_name(version):
            raise ManifestError(
                f"filename {filename!r} não corresponde à versão {version}."
            )

        try:
            size = int(data.get("size"))
        except (TypeError, ValueError) as exc:
            raise ManifestError("size deve ser um inteiro.") from exc
        if size < 0:
            raise ManifestError("size não pode ser negativo.")

        members_raw = data.get("members", ())
        if not isinstance(members_raw, (list, tuple)):
            raise ManifestError("members deve ser uma lista.")
        if len(members_raw) > 10000:
            raise ManifestError("members excede o limite de arquivos.")
        members: list[str] = []
        for item in members_raw:
            if not isinstance(item, str):
                raise ManifestError("members deve conter apenas textos.")
            try:
                members.append(validate_relative_member(item, "membro do ZIP"))
            except PathSecurityError as exc:
                raise ManifestError(str(exc)) from exc
        if len(members) != len(set(members)):
            raise ManifestError("members contém arquivos duplicados.")

        return cls(
            version=version,
            filename=filename,
            size=size,
            sha256=_require_sha256(data.get("sha256"), "sha256"),
            created_at=_require_text(data.get("created_at"), "created_at"),
            app_version=str(data.get("app_version") or ""),
            members=tuple(members),
        )

    @property
    def sort_key(self) -> tuple[str, int]:
        return (self.created_at, self.version)


@dataclass(frozen=True)
class IndexDocument:
    game_id: str
    versions: tuple[VersionInfo, ...]
    updated_at: str
    schema_version: int = INDEX_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "game_id": self.game_id,
            "updated_at": self.updated_at,
            "versions": [version.to_dict() for version in self.versions],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, raw: Any) -> "IndexDocument":
        data = _require_dict(raw, "index.json")
        schema_version = data.get("schema_version", INDEX_SCHEMA_VERSION)
        if schema_version != INDEX_SCHEMA_VERSION:
            raise ManifestError(
                f"schema_version não suportada em index.json: {schema_version!r}."
            )
        game_id = _require_text(data.get("game_id"), "game_id")
        updated_at = _require_text(data.get("updated_at"), "updated_at")
        versions_raw = data.get("versions")
        if not isinstance(versions_raw, list):
            raise ManifestError("versions deve ser uma lista.")

        versions = [VersionInfo.from_dict(item) for item in versions_raw]
        numbers = [version.version for version in versions]
        if len(numbers) != len(set(numbers)):
            raise ManifestError("index.json contém versões duplicadas.")
        names = [version.filename for version in versions]
        if len(names) != len(set(names)):
            raise ManifestError("index.json contém arquivos duplicados.")

        return cls(
            game_id=game_id,
            versions=tuple(sorted(versions, key=lambda item: item.sort_key)),
            updated_at=updated_at,
            schema_version=schema_version,
        )

    @classmethod
    def from_json(cls, raw: str | bytes) -> "IndexDocument":
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ManifestError("index.json não é JSON válido.") from exc
        return cls.from_dict(data)
