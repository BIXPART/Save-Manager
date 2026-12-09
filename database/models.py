"""Modelos de dados do Save Manager.

As regras de um jogo são definidas por sistema operacional e seguem o modelo
único descrito no AGENTS.md: ``save_roots``, ``include``, ``purge`` e
``restore_map``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping

WINDOWS = "windows"
LINUX = "linux"
SUPPORTED_OS: tuple[str, ...] = (WINDOWS, LINUX)

# Tipos de operação registrados no histórico.
OPERATION_SAVE = "save"
OPERATION_LOAD = "load"
OPERATION_CONFIG = "config"
OPERATION_IMPORT = "import"

# Situações de uma operação.
STATUS_RUNNING = "running"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_ROLLED_BACK = "rolled_back"


@dataclass(frozen=True)
class RestoreEntry:
    """Membro do ZIP associado ao destino local absoluto."""

    member: str
    target: str

    def to_dict(self) -> dict[str, str]:
        return {"member": self.member, "target": self.target}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RestoreEntry":
        return cls(member=str(data["member"]), target=str(data["target"]))


@dataclass(frozen=True)
class OSRules:
    """Regras de SAVE e LOAD para um sistema operacional."""

    save_roots: tuple[str, ...] = ()
    include: tuple[str, ...] = ()
    purge: tuple[str, ...] = ()
    restore_map: tuple[RestoreEntry, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "save_roots": list(self.save_roots),
            "include": list(self.include),
            "purge": list(self.purge),
            "restore_map": [entry.to_dict() for entry in self.restore_map],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "OSRules":
        return cls(
            save_roots=tuple(str(value) for value in data.get("save_roots", ())),
            include=tuple(str(value) for value in data.get("include", ())),
            purge=tuple(str(value) for value in data.get("purge", ())),
            restore_map=tuple(
                RestoreEntry.from_dict(entry)
                for entry in data.get("restore_map", ())
            ),
        )

    @classmethod
    def from_json(cls, raw: str | None) -> "OSRules":
        if not raw:
            return cls()
        return cls.from_dict(json.loads(raw))


@dataclass(frozen=True)
class Game:
    """Jogo cadastrado. O ``id`` é o UUID permanente."""

    id: str
    name: str
    icon_path: str | None
    created_at: str
    updated_at: str
    drive_folder_id: str | None = None
    drive_recovery_folder_id: str | None = None
    rules: Mapping[str, OSRules] = field(default_factory=dict)

    def rules_for(self, os_name: str) -> OSRules:
        return self.rules.get(os_name, OSRules())
