"""Drive falso em memória para testes sem rede."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from cloud.google_drive import (
    FOLDER_MIME,
    DriveClient,
    DriveItem,
    _item_from_api,
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class _Stored:
    id: str
    name: str
    parent_id: str | None
    mime_type: str
    data: bytes = b""
    app_properties: dict[str, str] = field(default_factory=dict)
    created_time: str = field(default_factory=_now)
    modified_time: str = field(default_factory=_now)


class FakeDriveClient(DriveClient):
    """Implementação determinística usada nos testes."""

    def __init__(self) -> None:
        self.files: dict[str, _Stored] = {}
        self.fail_upload = False
        self.fail_download = False
        self.fail_delete = False
        self.fail_list = False
        self.upload_md5_override: str | None = None

    # -- auxiliares -----------------------------------------------------

    def _new_id(self) -> str:
        return uuid.uuid4().hex

    def _to_item(self, stored: _Stored) -> DriveItem:
        md5 = None
        if not stored.mime_type == FOLDER_MIME:
            md5 = hashlib.md5(stored.data).hexdigest()
        return DriveItem(
            id=stored.id,
            name=stored.name,
            parent_id=stored.parent_id,
            mime_type=stored.mime_type,
            size=len(stored.data),
            md5=md5,
            app_properties=dict(stored.app_properties),
            created_time=stored.created_time,
            modified_time=stored.modified_time,
        )

    def by_name(self, name: str) -> _Stored:
        matches = [item for item in self.files.values() if item.name == name]
        if not matches:
            raise KeyError(name)
        return matches[-1]

    def backup_items(self) -> list[_Stored]:
        return [
            item
            for item in self.files.values()
            if item.name.startswith("backup_") and item.name.endswith(".zip")
        ]

    # -- interface ------------------------------------------------------

    def find_child(self, parent_id: str, name: str) -> DriveItem | None:
        if self.fail_list:
            raise RuntimeError("falha simulada de listagem")
        for item in self.files.values():
            if item.parent_id == parent_id and item.name == name:
                return self._to_item(item)
        return None

    def list_children(self, parent_id: str) -> list[DriveItem]:
        if self.fail_list:
            raise RuntimeError("falha simulada de listagem")
        return [
            self._to_item(item)
            for item in sorted(
                self.files.values(), key=lambda value: value.name
            )
            if item.parent_id == parent_id
        ]

    def create_folder(self, name: str, parent_id: str) -> DriveItem:
        stored = _Stored(
            id=self._new_id(),
            name=name,
            parent_id=parent_id,
            mime_type=FOLDER_MIME,
        )
        self.files[stored.id] = stored
        return self._to_item(stored)

    def get(self, file_id: str) -> DriveItem | None:
        stored = self.files.get(file_id)
        return self._to_item(stored) if stored else None

    def upload_file(
        self,
        local_path: str | Path,
        parent_id: str,
        name: str,
        app_properties,
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        if self.fail_upload:
            raise RuntimeError("falha simulada de upload")
        data = Path(local_path).read_bytes()
        return self.upload_bytes(
            data,
            parent_id,
            name,
            "application/zip",
            app_properties,
            existing_id=existing_id,
        )

    def upload_bytes(
        self,
        data: bytes,
        parent_id: str,
        name: str,
        mime_type: str,
        app_properties,
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        if self.fail_upload:
            raise RuntimeError("falha simulada de upload")
        if existing_id and existing_id in self.files:
            stored = self.files[existing_id]
            stored.name = name
            stored.data = data
            stored.mime_type = mime_type
            stored.app_properties = dict(app_properties)
            stored.modified_time = _now()
        else:
            stored = _Stored(
                id=self._new_id(),
                name=name,
                parent_id=parent_id,
                mime_type=mime_type,
                data=data,
                app_properties=dict(app_properties),
            )
            self.files[stored.id] = stored
        return self._to_item(stored)

    def download_file(self, file_id: str, destination: str | Path) -> None:
        if self.fail_download:
            raise RuntimeError("falha simulada de download")
        stored = self.files.get(file_id)
        if stored is None:
            raise RuntimeError("arquivo inexistente no Drive falso")
        Path(destination).write_bytes(stored.data)

    def download_bytes(self, file_id: str) -> bytes:
        if self.fail_download:
            raise RuntimeError("falha simulada de download")
        stored = self.files.get(file_id)
        if stored is None:
            raise RuntimeError("arquivo inexistente no Drive falso")
        return stored.data

    def delete_file(self, file_id: str) -> None:
        if self.fail_delete:
            raise RuntimeError("falha simulada de exclusão")
        self.files.pop(file_id, None)
