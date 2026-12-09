"""Cliente do Google Drive e repositório dos arquivos do Save Manager.

A autenticação usa o fluxo OAuth 2.0 para aplicativo desktop (loopback). O
primeiro consentimento abre o navegador; depois o refresh token é reutilizado
em silêncio. Tokens ficam no keyring do sistema (ou DPAPI no Windows) e nunca
são gravados em logs, no SQLite ou no repositório.
"""

from __future__ import annotations

import ctypes
import io
import json
import os
import re
import stat
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

import keyring
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import (
    MediaFileUpload,
    MediaIoBaseDownload,
    MediaIoBaseUpload,
)
from keyring.errors import KeyringError

try:  # httplib2 acompanha o google-api-python-client
    from httplib2 import HttpLib2Error
except Exception:  # pragma: no cover - fallback defensivo
    class HttpLib2Error(Exception):
        """Fallback quando httplib2 não está disponível."""


_NETWORK_ERRORS = (OSError, TransportError, HttpLib2Error)

from core import app_paths
from core.errors import (
    ConfigurationError,
    DriveError,
    ManifestError,
    NotAuthenticatedError,
)
from core.version import APP_VERSION
from cloud.manifest import (
    GAME_MANIFEST_NAME,
    INDEX_NAME,
    GameManifest,
    IndexDocument,
    VersionInfo,
    backup_name,
    parse_backup_name,
    utc_now,
)

DEFAULT_SCOPES = ("https://www.googleapis.com/auth/drive.file",)
CREDENTIALS_ENV = "SAVE_MANAGER_CREDENTIALS"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CREDENTIALS = PROJECT_ROOT / "configs" / "credentials.json"
APP_FOLDER_NAME = "SaveManager"
FOLDER_MIME = "application/vnd.google-apps.folder"
TOKEN_SERVICE = "SaveManager"
TOKEN_USERNAME = "google-drive"

_FILE_FIELDS = (
    "id,name,mimeType,size,md5Checksum,appProperties,createdTime,"
    "modifiedTime,parents"
)
_QUERY_SPECIAL = re.compile(r"([\\'])")


# ---------------------------------------------------------------------------
# Modelos e interface do Drive
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DriveItem:
    id: str
    name: str
    parent_id: str | None = None
    mime_type: str = "application/octet-stream"
    size: int = 0
    md5: str | None = None
    app_properties: Mapping[str, str] = field(default_factory=dict)
    created_time: str | None = None
    modified_time: str | None = None

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME


class DriveClient(ABC):
    """Operações primitivas usadas pelo repositório (e pelo Drive falso)."""

    @abstractmethod
    def find_child(self, parent_id: str, name: str) -> DriveItem | None:
        ...

    @abstractmethod
    def list_children(self, parent_id: str) -> list[DriveItem]:
        ...

    @abstractmethod
    def create_folder(self, name: str, parent_id: str) -> DriveItem:
        ...

    @abstractmethod
    def get(self, file_id: str) -> DriveItem | None:
        ...

    @abstractmethod
    def upload_file(
        self,
        local_path: str | Path,
        parent_id: str,
        name: str,
        app_properties: Mapping[str, str],
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        ...

    @abstractmethod
    def upload_bytes(
        self,
        data: bytes,
        parent_id: str,
        name: str,
        mime_type: str,
        app_properties: Mapping[str, str],
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        ...

    @abstractmethod
    def download_file(self, file_id: str, destination: str | Path) -> None:
        ...

    @abstractmethod
    def download_bytes(self, file_id: str) -> bytes:
        ...

    @abstractmethod
    def delete_file(self, file_id: str) -> None:
        ...


# ---------------------------------------------------------------------------
# Armazenamento seguro de tokens
# ---------------------------------------------------------------------------


class TokenStore(ABC):
    insecure = False

    @abstractmethod
    def load(self) -> str | None:
        ...

    @abstractmethod
    def save(self, token_json: str) -> None:
        ...

    @abstractmethod
    def delete(self) -> None:
        ...


class KeyringTokenStore(TokenStore):
    def __init__(self, service: str = TOKEN_SERVICE, username: str = TOKEN_USERNAME):
        self.service = service
        self.username = username

    def load(self) -> str | None:
        try:
            return keyring.get_password(self.service, self.username)
        except KeyringError:
            return None

    def save(self, token_json: str) -> None:
        keyring.set_password(self.service, self.username, token_json)

    def delete(self) -> None:
        try:
            keyring.delete_password(self.service, self.username)
        except KeyringError:
            pass

    @classmethod
    def available(cls) -> bool:
        probe_user = f"probe-{os.getpid()}-{time.time_ns()}"
        store = cls(service=TOKEN_SERVICE, username=probe_user)
        try:
            store.save("ok")
            loaded = store.load()
            store.delete()
            return loaded == "ok"
        except Exception:
            return False


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI indisponível.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_wchar_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(ctypes.c_wchar_p),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(_DataBlob),
    ]

    buffer = ctypes.create_string_buffer(data, len(data))
    in_blob = _DataBlob(
        len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
    )
    out_blob = _DataBlob()
    try:
        if protect:
            ok = crypt32.CryptProtectData(
                ctypes.byref(in_blob),
                None,
                None,
                None,
                None,
                0,
                ctypes.byref(out_blob),
            )
        else:
            description = ctypes.c_wchar_p()
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(in_blob),
                ctypes.byref(description),
                None,
                None,
                None,
                0,
                ctypes.byref(out_blob),
            )
        if not ok:
            raise OSError("Falha no DPAPI.")
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


class DpapiTokenStore(TokenStore):
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (app_paths.app_data_dir() / "tokens" / "drive.bin")

    def load(self) -> str | None:
        if not self.path.is_file():
            return None
        try:
            return _dpapi(self.path.read_bytes(), protect=False).decode("utf-8")
        except Exception:
            return None

    def save(self, token_json: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_bytes(_dpapi(token_json.encode("utf-8"), protect=True))
        _chmod_private(temporary)
        os.replace(temporary, self.path)
        _chmod_private(self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


class FileTokenStore(TokenStore):
    """Último recurso: arquivo com permissões restritas, sem criptografia."""

    insecure = True

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (app_paths.app_data_dir() / "tokens" / "drive.json")

    def load(self) -> str | None:
        if not self.path.is_file():
            return None
        try:
            return self.path.read_text(encoding="utf-8")
        except OSError:
            return None

    def save(self, token_json: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(token_json, encoding="utf-8")
        _chmod_private(temporary)
        os.replace(temporary, self.path)
        _chmod_private(self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def _chmod_private(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def default_token_store() -> TokenStore:
    if KeyringTokenStore.available():
        return KeyringTokenStore()
    if sys.platform == "win32":
        try:
            encrypted = _dpapi(b"probe", protect=True)
            if _dpapi(encrypted, protect=False) == b"probe":
                return DpapiTokenStore()
        except Exception:
            pass
    return FileTokenStore()


# ---------------------------------------------------------------------------
# Autenticação
# ---------------------------------------------------------------------------


def credentials_path() -> Path:
    override = os.environ.get(CREDENTIALS_ENV)
    if override:
        return Path(override).expanduser()
    if DEFAULT_CREDENTIALS.is_file():
        return DEFAULT_CREDENTIALS
    return app_paths.app_data_dir() / "credentials.json"


def load_credentials(
    *,
    interactive: bool,
    token_store: TokenStore | None = None,
    warn: Callable[[str], None] | None = None,
) -> Credentials:
    """Carrega, renova ou solicita as credenciais OAuth do Drive."""
    store = token_store or default_token_store()
    if token_store is None and store.insecure and warn is not None:
        warn(
            "Armazenamento seguro indisponível; o token do Drive será "
            "guardado em arquivo local protegido por permissões."
        )

    raw = store.load()
    credentials: Credentials | None = None
    if raw:
        try:
            credentials = Credentials.from_authorized_user_info(
                json.loads(raw), list(DEFAULT_SCOPES)
            )
        except Exception:
            credentials = None
            store.delete()

    if credentials is not None:
        if credentials.valid:
            return credentials
        if credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
                store.save(credentials.to_json())
                return credentials
            except RefreshError as exc:
                if "invalid_grant" in str(exc).lower():
                    store.delete()
                else:
                    raise DriveError(
                        "Não foi possível renovar a autorização do Google "
                        "Drive. Verifique a conexão e tente novamente."
                    ) from exc
            except Exception as exc:
                raise DriveError(
                    "Falha de rede ao renovar a autorização do Google "
                    "Drive. Verifique a conexão e tente novamente."
                ) from exc

    if not interactive:
        raise NotAuthenticatedError(
            "O Google Drive ainda não foi autorizado. Execute um SAVE ou "
            "LOAD para autorizar no navegador."
        )

    path = credentials_path()
    if not path.is_file():
        raise ConfigurationError(
            f"Arquivo de credenciais não encontrado: {path}. "
            "Siga as instruções em configs/README.md."
        )

    try:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(path), list(DEFAULT_SCOPES)
        )
    except Exception as exc:
        raise ConfigurationError(
            "O arquivo configs/credentials.json não é um cliente OAuth "
            "válido do tipo App para computador."
        ) from exc

    try:
        credentials = flow.run_local_server(
            host="localhost",
            port=0,
            open_browser=True,
            authorization_prompt_message=(
                "Autorize o Save Manager no navegador para continuar."
            ),
            success_message=(
                "Autorização concluída. Você pode fechar esta janela."
            ),
            timeout_seconds=300,
        )
    except Exception as exc:
        raise NotAuthenticatedError(
            "Não foi possível concluir a autorização do Google Drive. "
            "Tente novamente."
        ) from exc

    try:
        store.save(credentials.to_json())
    except Exception:
        fallback = FileTokenStore()
        fallback.save(credentials.to_json())
        if warn is not None:
            warn(
                "Não foi possível usar o armazenamento seguro; o token foi "
                "gravado em arquivo local protegido."
            )
    return credentials


# ---------------------------------------------------------------------------
# Cliente real do Google Drive
# ---------------------------------------------------------------------------


def _escape_query(value: str) -> str:
    return _QUERY_SPECIAL.sub(r"\\\1", value)


def _http_error(exc: HttpError) -> DriveError:
    status = getattr(getattr(exc, "resp", None), "status", None)
    reason = str(getattr(exc, "reason", "") or "").strip()
    if status == 401:
        return NotAuthenticatedError(
            "A autorização do Google Drive expirou. Autorize novamente."
        )
    if status == 403:
        return DriveError(
            "O Google Drive recusou a operação (permissão ou cota). "
            + (f"Detalhe: {reason}" if reason else "")
        )
    if status == 404:
        return DriveError("Arquivo ou pasta não encontrado no Google Drive.")
    suffix = f" Detalhe: {reason}" if reason else ""
    return DriveError(
        f"Falha ao acessar o Google Drive (HTTP {status}).{suffix}"
    )


def _item_from_api(data: Mapping) -> DriveItem:
    parents = data.get("parents") or []
    return DriveItem(
        id=str(data["id"]),
        name=str(data.get("name") or ""),
        parent_id=str(parents[0]) if parents else None,
        mime_type=str(data.get("mimeType") or "application/octet-stream"),
        size=int(data.get("size") or 0),
        md5=(str(data["md5Checksum"]) if data.get("md5Checksum") else None),
        app_properties=dict(data.get("appProperties") or {}),
        created_time=data.get("createdTime"),
        modified_time=data.get("modifiedTime"),
    )


class GoogleDriveClient(DriveClient):
    def __init__(self, service) -> None:
        self.service = service

    def _execute(self, request):
        for attempt in range(6):
            try:
                return request.execute(num_retries=0)
            except HttpError as exc:
                status = getattr(getattr(exc, "resp", None), "status", None)
                if status in (429, 500, 502, 503, 504) and attempt < 5:
                    time.sleep(min(2**attempt, 16))
                    continue
                raise _http_error(exc) from exc
            except _NETWORK_ERRORS as exc:
                if attempt < 5:
                    time.sleep(min(2**attempt, 16))
                    continue
                raise DriveError(
                    "Falha de rede ao acessar o Google Drive."
                ) from exc
        raise DriveError("O Google Drive não respondeu após várias tentativas.")

    def find_child(self, parent_id: str, name: str) -> DriveItem | None:
        query = (
            f"'{_escape_query(parent_id)}' in parents and "
            f"name = '{_escape_query(name)}' and trashed = false"
        )
        response = self._execute(
            self.service.files().list(
                q=query,
                spaces="drive",
                fields=f"files({_FILE_FIELDS})",
                pageSize=10,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
        )
        files = response.get("files", [])
        return _item_from_api(files[0]) if files else None

    def list_children(self, parent_id: str) -> list[DriveItem]:
        items: list[DriveItem] = []
        token: str | None = None
        while True:
            response = self._execute(
                self.service.files().list(
                    q=(
                        f"'{_escape_query(parent_id)}' in parents and "
                        f"trashed = false"
                    ),
                    spaces="drive",
                    fields=f"nextPageToken, files({_FILE_FIELDS})",
                    pageSize=1000,
                    pageToken=token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
            )
            items.extend(
                _item_from_api(data) for data in response.get("files", [])
            )
            token = response.get("nextPageToken")
            if not token:
                return items

    def create_folder(self, name: str, parent_id: str) -> DriveItem:
        data = self._execute(
            self.service.files().create(
                body={
                    "name": name,
                    "mimeType": FOLDER_MIME,
                    "parents": [parent_id],
                },
                fields=_FILE_FIELDS,
                supportsAllDrives=True,
            )
        )
        return _item_from_api(data)

    def get(self, file_id: str) -> DriveItem | None:
        try:
            data = self._execute(
                self.service.files().get(
                    fileId=file_id,
                    fields=_FILE_FIELDS,
                    supportsAllDrives=True,
                )
            )
        except DriveError as exc:
            if "não encontrado" in str(exc):
                return None
            raise
        return _item_from_api(data)

    def upload_file(
        self,
        local_path: str | Path,
        parent_id: str,
        name: str,
        app_properties: Mapping[str, str],
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        local_path = Path(local_path)
        mime = "application/zip" if local_path.suffix.lower() == ".zip" else (
            "application/json"
        )
        media = MediaFileUpload(
            str(local_path),
            mimetype=mime,
            resumable=False,
        )
        body = {
            "name": name,
            "appProperties": dict(app_properties),
        }
        if existing_id:
            data = self._execute(
                self.service.files().update(
                    fileId=existing_id,
                    body=body,
                    media_body=media,
                    fields=_FILE_FIELDS,
                    supportsAllDrives=True,
                )
            )
        else:
            body["parents"] = [parent_id]
            data = self._execute(
                self.service.files().create(
                    body=body,
                    media_body=media,
                    fields=_FILE_FIELDS,
                    supportsAllDrives=True,
                )
            )
        return _item_from_api(data)

    def upload_bytes(
        self,
        data: bytes,
        parent_id: str,
        name: str,
        mime_type: str,
        app_properties: Mapping[str, str],
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        media = MediaIoBaseUpload(
            io.BytesIO(data), mimetype=mime_type, resumable=False
        )
        body = {
            "name": name,
            "appProperties": dict(app_properties),
        }
        if existing_id:
            response = self._execute(
                self.service.files().update(
                    fileId=existing_id,
                    body=body,
                    media_body=media,
                    fields=_FILE_FIELDS,
                    supportsAllDrives=True,
                )
            )
        else:
            body["parents"] = [parent_id]
            response = self._execute(
                self.service.files().create(
                    body=body,
                    media_body=media,
                    fields=_FILE_FIELDS,
                    supportsAllDrives=True,
                )
            )
        return _item_from_api(response)

    def download_file(self, file_id: str, destination: str | Path) -> None:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            try:
                request = self.service.files().get_media(
                    fileId=file_id, supportsAllDrives=True
                )
                with open(destination, "wb") as handle:
                    downloader = MediaIoBaseDownload(
                        handle, request, chunksize=8 * 1024 * 1024
                    )
                    done = False
                    while not done:
                        _status, done = downloader.next_chunk()
                return
            except HttpError as exc:
                status = getattr(getattr(exc, "resp", None), "status", None)
                if status in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(min(2**attempt, 8))
                    continue
                raise _http_error(exc) from exc
            except _NETWORK_ERRORS as exc:
                if attempt < 3:
                    time.sleep(min(2**attempt, 8))
                    continue
                raise DriveError(
                    "Falha de rede ao baixar o backup."
                ) from exc

    def download_bytes(self, file_id: str) -> bytes:
        buffer = io.BytesIO()
        request = self.service.files().get_media(
            fileId=file_id, supportsAllDrives=True
        )
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        try:
            while not done:
                _status, done = downloader.next_chunk()
        except HttpError as exc:
            raise _http_error(exc) from exc
        except _NETWORK_ERRORS as exc:
            raise DriveError(
                "Falha de rede ao baixar dados do Google Drive."
            ) from exc
        return buffer.getvalue()

    def delete_file(self, file_id: str) -> None:
        try:
            self._execute(
                self.service.files().delete(
                    fileId=file_id, supportsAllDrives=True
                )
            )
        except DriveError as exc:
            if "não encontrado" in str(exc):
                return
            raise


def build_drive_client(
    *,
    interactive: bool = True,
    credentials: Credentials | None = None,
    warn: Callable[[str], None] | None = None,
) -> GoogleDriveClient:
    creds = credentials or load_credentials(
        interactive=interactive, warn=warn
    )
    try:
        service = build("drive", "v3", credentials=creds, cache_discovery=False)
    except Exception as exc:
        raise DriveError(
            "Não foi possível inicializar o cliente do Google Drive."
        ) from exc
    return GoogleDriveClient(service)


# ---------------------------------------------------------------------------
# Repositório de alto nível
# ---------------------------------------------------------------------------


class DriveRepository:
    """Organiza ``SaveManager/<UUID>/`` e ``Recovery/`` no Drive."""

    def __init__(
        self,
        client: DriveClient,
        *,
        temp_dir: str | Path | None = None,
    ) -> None:
        self.client = client
        self.temp_dir = Path(temp_dir or app_paths.temp_dir())
        self._root_id: str | None = None

    # -- pastas --------------------------------------------------------

    def root_id(self) -> str:
        if self._root_id is None:
            item = self.client.find_child("root", APP_FOLDER_NAME)
            if item is None:
                item = self.client.create_folder(APP_FOLDER_NAME, "root")
            self._root_id = item.id
        return self._root_id

    def ensure_game_folders(
        self,
        game_id: str,
        folder_id: str | None = None,
        recovery_id: str | None = None,
    ) -> tuple[str, str]:
        folder = self._folder(folder_id) if folder_id else None
        if folder is None:
            folder = self.client.find_child(self.root_id(), game_id)
        if folder is None:
            folder = self.client.create_folder(game_id, self.root_id())

        recovery = self._folder(recovery_id) if recovery_id else None
        if recovery is None:
            recovery = self.client.find_child(folder.id, "Recovery")
        if recovery is None:
            recovery = self.client.create_folder("Recovery", folder.id)
        return folder.id, recovery.id

    def _folder(self, file_id: str) -> DriveItem | None:
        item = self.client.get(file_id)
        if item is None or not item.is_folder:
            return None
        return item

    # -- game.json -----------------------------------------------------

    def read_game_manifest(
        self, folder_id: str
    ) -> tuple[GameManifest | None, str | None]:
        item = self.client.find_child(folder_id, GAME_MANIFEST_NAME)
        if item is None:
            return None, None
        raw = self.client.download_bytes(item.id)
        return GameManifest.from_json(raw), item.id

    def write_game_manifest(
        self,
        manifest: GameManifest,
        folder_id: str,
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        if existing_id is None:
            item = self.client.find_child(folder_id, GAME_MANIFEST_NAME)
            existing_id = item.id if item else None
        return self.client.upload_bytes(
            manifest.to_json().encode("utf-8"),
            folder_id,
            GAME_MANIFEST_NAME,
            "application/json",
            {
                "schema_version": str(manifest.schema_version),
                "game_id": manifest.game_id,
                "app": "SaveManager",
            },
            existing_id=existing_id,
        )

    # -- index.json ----------------------------------------------------

    def read_versions(
        self, game_id: str, recovery_id: str
    ) -> tuple[list[VersionInfo], bool]:
        stored_names = {
            item.name
            for item in self.client.list_children(recovery_id)
            if not item.is_folder and parse_backup_name(item.name) is not None
        }
        item = self.client.find_child(recovery_id, INDEX_NAME)
        if item is not None:
            try:
                raw = self.client.download_bytes(item.id)
                document = IndexDocument.from_json(raw)
                if document.game_id != game_id:
                    raise ManifestError(
                        "O index.json pertence a outro jogo."
                    )
                indexed_names = {
                    version.filename for version in document.versions
                }
                if indexed_names == stored_names:
                    return list(document.versions), False
            except (ManifestError, DriveError):
                pass
        versions = self.rebuild_index(game_id, recovery_id)
        return versions, True

    def rebuild_index(
        self, game_id: str, recovery_id: str
    ) -> list[VersionInfo]:
        """Reconstrói o índice a partir dos ZIPs presentes no Recovery."""
        by_version: dict[int, VersionInfo] = {}
        for item in self.client.list_children(recovery_id):
            if item.is_folder:
                continue
            version = parse_backup_name(item.name)
            if version is None:
                continue
            sha = str(item.app_properties.get("sha256", "")).lower()
            size = item.size
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                sha = self._hash_remote(item)
                if size <= 0:
                    size = self._remote_size(item)
            candidate = VersionInfo(
                version=version,
                filename=item.name,
                size=max(size, 0),
                sha256=sha,
                created_at=(
                    item.app_properties.get("created_at")
                    or item.created_time
                    or utc_now()
                ),
                app_version=item.app_properties.get("app_version", ""),
                file_id=item.id,
            )
            previous = by_version.get(version)
            if previous is None or candidate.created_at > previous.created_at:
                by_version[version] = candidate

        versions = sorted(by_version.values(), key=lambda v: v.sort_key)
        self.write_index(
            IndexDocument(
                game_id=game_id,
                versions=tuple(versions),
                updated_at=utc_now(),
            ),
            recovery_id,
        )
        return versions

    def _hash_remote(self, item: DriveItem) -> str:
        import hashlib

        self.temp_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.temp_dir / f"rebuild-{item.id}.zip"
        try:
            self.client.download_file(item.id, temporary)
            digest = hashlib.sha256()
            with open(temporary, "rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
            return digest.hexdigest()
        finally:
            temporary.unlink(missing_ok=True)

    def _remote_size(self, item: DriveItem) -> int:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.temp_dir / f"size-{item.id}.zip"
        try:
            self.client.download_file(item.id, temporary)
            return temporary.stat().st_size
        finally:
            temporary.unlink(missing_ok=True)

    def write_index(
        self,
        document: IndexDocument,
        recovery_id: str,
        *,
        existing_id: str | None = None,
    ) -> DriveItem:
        if existing_id is None:
            item = self.client.find_child(recovery_id, INDEX_NAME)
            existing_id = item.id if item else None
        return self.client.upload_bytes(
            document.to_json().encode("utf-8"),
            recovery_id,
            INDEX_NAME,
            "application/json",
            {
                "schema_version": str(document.schema_version),
                "game_id": document.game_id,
                "app": "SaveManager",
            },
            existing_id=existing_id,
        )

    # -- backups -------------------------------------------------------

    def upload_backup(
        self,
        recovery_id: str,
        local_path: str | Path,
        *,
        version: int,
        sha256: str,
        created_at: str,
        app_version: str = APP_VERSION,
    ) -> DriveItem:
        filename = backup_name(version)
        return self.client.upload_file(
            local_path,
            recovery_id,
            filename,
            {
                "sha256": sha256,
                "version": str(version),
                "created_at": created_at,
                "app_version": app_version,
                "app": "SaveManager",
            },
        )

    def find_backup(
        self, recovery_id: str, filename: str
    ) -> DriveItem | None:
        item = self.client.find_child(recovery_id, filename)
        if item is None or item.is_folder:
            return None
        return item

    def download_backup(
        self,
        recovery_id: str,
        filename: str,
        destination: str | Path,
    ) -> DriveItem:
        item = self.find_backup(recovery_id, filename)
        if item is None:
            raise DriveError(
                f"O backup {filename} não foi encontrado no Google Drive."
            )
        self.client.download_file(item.id, destination)
        return item

    def delete_backup(self, recovery_id: str, filename: str) -> None:
        item = self.find_backup(recovery_id, filename)
        if item is not None:
            self.client.delete_file(item.id)
