"""Coleta, compactação e validação segura de arquivos de save.

Toda operação usa ``core.path_safety`` para impedir que caminhos escapem dos
``save_roots``. Os ZIPs são validados contra zip-slip, links simbólicos,
nomes duplicados e limites de descompressão antes de qualquer extração.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from core.errors import ConfigurationError, OperationError
from core.path_safety import (
    PathSecurityError,
    ensure_within,
    is_within,
    resolve_path,
    validate_relative_member,
)
from database.models import OSRules

_CHUNK = 1024 * 1024
_MAX_ZIP_BYTES = 50 * 1024 * 1024 * 1024
_MAX_ZIP_MEMBERS = 100_000
_MAX_RATIO = 1000

Progress = Callable[[str], None]


@dataclass(frozen=True)
class CollectedFile:
    source: Path
    member: str
    size: int


@dataclass(frozen=True)
class ZipValidation:
    members: tuple[str, ...]
    total_size: int


@dataclass(frozen=True)
class ZipResult:
    path: Path
    sha256: str
    md5: str
    size: int
    members: tuple[str, ...]


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def md5_file(path: str | Path) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_free_space(directory: str | Path, required: int, label: str) -> None:
    """Falha com mensagem clara quando o disco não tem espaço suficiente."""
    directory = Path(directory)
    probe = directory
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError as exc:
        raise OperationError(
            f"Não foi possível verificar o espaço livre em {directory}."
        ) from exc
    if required > free:
        raise OperationError(
            f"Espaço insuficiente {label}: são necessários "
            f"{_format_bytes(required)} e há {_format_bytes(free)} livres."
        )


def _format_bytes(value: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{value} B"


def _has_wildcard(value: str) -> bool:
    return any(char in value for char in "*?[")


def _is_regular_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except OSError:
        return False


def _walk_directory(
    base: Path,
    member_prefix: str,
    root: Path,
    collected: dict[str, CollectedFile],
) -> None:
    """Percorre um diretório sem seguir links que escapem do root."""
    base_real = Path(os.path.realpath(base))
    if not is_within(base_real, root):
        raise PathSecurityError(
            f"Diretório fora dos diretórios autorizados: {base}"
        )

    for current, dirnames, filenames in os.walk(base, followlinks=False):
        current_path = Path(current)

        safe_dirs: list[str] = []
        for name in dirnames:
            candidate = current_path / name
            if candidate.is_symlink():
                target = Path(os.path.realpath(candidate))
                if not is_within(target, root):
                    raise PathSecurityError(
                        f"Link simbólico escapa do diretório autorizado: "
                        f"{candidate}"
                    )
                # Não segue diretórios simbólicos para evitar ciclos.
                continue
            safe_dirs.append(name)
        dirnames[:] = safe_dirs

        for name in filenames:
            candidate = current_path / name
            if candidate.is_symlink():
                target = Path(os.path.realpath(candidate))
                if not is_within(target, root):
                    raise PathSecurityError(
                        f"Link simbólico escapa do diretório autorizado: "
                        f"{candidate}"
                    )
                if not target.is_file():
                    continue
            elif not candidate.is_file():
                continue

            relative = candidate.relative_to(base).as_posix()
            member = (
                f"{member_prefix}/{relative}" if member_prefix else relative
            )
            member = validate_relative_member(member, "membro do backup")

            previous = collected.get(member)
            if previous is not None:
                if previous.source == candidate:
                    continue
                raise ConfigurationError(
                    f"O mesmo caminho relativo foi encontrado em mais de um "
                    f"save_root: {member}"
                )
            collected[member] = CollectedFile(
                source=candidate,
                member=member,
                size=candidate.stat().st_size,
            )


def _add_match(
    match: Path,
    root: Path,
    collected: dict[str, CollectedFile],
) -> None:
    try:
        relative = match.relative_to(root)
    except ValueError as exc:
        raise PathSecurityError(
            f"Arquivo fora do diretório autorizado: {match}"
        ) from exc

    member_base = validate_relative_member(
        relative.as_posix(), "membro do backup"
    )
    if match.is_symlink():
        target = Path(os.path.realpath(match))
        if not is_within(target, root):
            raise PathSecurityError(
                f"Link simbólico escapa do diretório autorizado: {match}"
            )
        if target.is_dir():
            _walk_directory(match, member_base, root, collected)
        elif target.is_file():
            collected[member_base] = CollectedFile(
                source=match,
                member=member_base,
                size=target.stat().st_size,
            )
        return

    if match.is_dir():
        _walk_directory(match, member_base, root, collected)
    elif match.is_file():
        collected[member_base] = CollectedFile(
            source=match,
            member=member_base,
            size=match.stat().st_size,
        )


def collect_files(
    rules: OSRules, env: Mapping[str, str] | None = None
) -> list[CollectedFile]:
    """Resolve ``include`` dentro de cada ``save_root`` e coleta arquivos."""
    if not rules.save_roots:
        raise ConfigurationError(
            "Nenhum save_root foi configurado para este sistema operacional."
        )
    if not rules.include:
        raise ConfigurationError(
            "Nenhum arquivo ou pasta foi configurado em include."
        )

    roots = [resolve_path(root, env) for root in rules.save_roots]
    existing_roots = [root for root in roots if root.exists()]
    if not existing_roots:
        raise OperationError(
            "Nenhum dos diretórios base configurados existe neste computador."
        )

    collected: dict[str, CollectedFile] = {}
    for root in existing_roots:
        for include in rules.include:
            clean = validate_relative_member(include, "include")
            if _has_wildcard(clean):
                for match in root.glob(clean):
                    if not is_within(Path(os.path.realpath(match)), root):
                        raise PathSecurityError(
                            f"Padrão include escapou do diretório autorizado: "
                            f"{include!r}"
                        )
                    _add_match(match, root, collected)
                continue

            lexical = root.joinpath(*clean.split("/"))
            if not lexical.exists():
                continue
            if os.path.islink(lexical) and not is_within(
                Path(os.path.realpath(lexical)), root
            ):
                raise PathSecurityError(
                    f"Link simbólico escapa do diretório autorizado: {lexical}"
                )
            _add_match(lexical, root, collected)

    if not collected:
        raise OperationError(
            "Nenhum arquivo de save foi encontrado. O SAVE não cria "
            "backup vazio."
        )

    for item in collected.values():
        if not _is_regular_file(item.source):
            raise OperationError(
                f"O arquivo não pôde ser lido como arquivo regular: "
                f"{item.source}"
            )

    return sorted(collected.values(), key=lambda item: item.member)


def validate_zip(
    path: str | Path,
    *,
    expected_sha256: str | None = None,
    max_total_bytes: int = _MAX_ZIP_BYTES,
    max_members: int = _MAX_ZIP_MEMBERS,
) -> ZipValidation:
    """Valida estrutura, nomes e limites de um pacote ZIP."""
    path = Path(path)
    if not path.is_file():
        raise OperationError(f"Pacote ZIP não encontrado: {path}")
    if expected_sha256 is not None:
        actual = sha256_file(path)
        if actual.lower() != expected_sha256.lower():
            raise OperationError(
                "O SHA-256 do pacote baixado não corresponde ao índice."
            )

    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if not infos:
                raise OperationError("O pacote ZIP está vazio.")
            if len(infos) > max_members:
                raise OperationError(
                    "O pacote ZIP contém arquivos demais para ser aceito."
                )

            members: list[str] = []
            seen: set[str] = set()
            total = 0
            compressed = 0
            for info in infos:
                if info.flag_bits & 0x1:
                    raise OperationError(
                        f"O pacote ZIP contém arquivo criptografado: "
                        f"{info.filename!r}"
                    )
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise OperationError(
                        f"O pacote ZIP contém link simbólico: "
                        f"{info.filename!r}"
                    )

                try:
                    clean = validate_relative_member(
                        info.filename, "membro do ZIP"
                    )
                except PathSecurityError as exc:
                    raise OperationError(str(exc)) from exc

                if info.is_dir():
                    continue
                key = os.path.normcase(clean)
                if key in seen:
                    raise OperationError(
                        f"O pacote ZIP contém nomes duplicados: {clean!r}"
                    )
                seen.add(key)
                members.append(clean)
                total += info.file_size
                compressed += info.compress_size
                if total > max_total_bytes:
                    raise OperationError(
                        "O pacote ZIP excede o limite de descompressão."
                    )

            if not members:
                raise OperationError("O pacote ZIP não contém arquivos.")
            if compressed > 0 and total / compressed > _MAX_RATIO:
                raise OperationError(
                    "O pacote ZIP tem taxa de compressão suspeita."
                )
    except zipfile.BadZipFile as exc:
        raise OperationError("O pacote ZIP está corrompido ou inválido.") from exc

    return ZipValidation(members=tuple(members), total_size=total)


def create_zip(
    files: Iterable[CollectedFile],
    zip_path: Path,
    staging_dir: Path,
    progress: Progress | None = None,
) -> ZipResult:
    """Copia os arquivos para uma área temporária e compacta em ZIP.

    A cópia intermediária evita compactar um arquivo que mude no meio da
    leitura. O staging é sempre removido ao final.
    """
    files = list(files)
    staging_dir.mkdir(parents=True, exist_ok=False)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[str, Path]] = []
    try:
        for index, item in enumerate(files, start=1):
            destination = staging_dir.joinpath(*item.member.split("/"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item.source, destination)
            if destination.stat().st_size != item.size:
                raise OperationError(
                    f"O arquivo mudou durante a cópia: {item.source}"
                )
            staged.append((item.member, destination))
            if progress is not None and index % 25 == 0:
                progress(f"Copiando arquivos ({index}/{len(files)})")

        with zipfile.ZipFile(
            zip_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            allowZip64=True,
        ) as archive:
            for member, source in staged:
                archive.write(source, arcname=member)

        validation = validate_zip(zip_path)
        return ZipResult(
            path=zip_path,
            sha256=sha256_file(zip_path),
            md5=md5_file(zip_path),
            size=zip_path.stat().st_size,
            members=validation.members,
        )
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


def ensure_target_parent(
    target: str | Path,
    roots: Iterable[str | Path],
) -> list[Path]:
    """Cria o diretório pai do destino e confirma que ele está no root.

    Devolve a lista de diretórios criados, do mais externo ao mais interno.
    """
    roots = list(roots)
    target = Path(target)
    created: list[Path] = []

    parent = target.parent
    missing: list[Path] = []
    probe = parent
    while not probe.exists() and probe.parent != probe:
        missing.append(probe)
        probe = probe.parent
    for directory in reversed(missing):
        directory.mkdir()
        created.append(directory)

    ensure_within(Path(os.path.realpath(parent)), roots)
    ensure_within(Path(os.path.realpath(target)), roots)
    return created


def extract_member(
    archive: zipfile.ZipFile,
    member: str,
    destination: str | Path,
) -> str:
    """Extrai um membro usando arquivo temporário + renomeação atômica.

    Devolve o SHA-256 do conteúdo extraído. O CRC do ZIP é conferido pelo
    ``zipfile`` ao ler até o fim.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.parent / (
        f".{destination.name}.{uuid.uuid4().hex}.tmp"
    )

    digest = hashlib.sha256()
    try:
        with archive.open(member, "r") as source, open(temporary, "wb") as output:
            while chunk := source.read(_CHUNK):
                output.write(chunk)
                digest.update(chunk)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def extract_to_directory(
    archive: zipfile.ZipFile,
    member: str,
    directory: str | Path,
) -> Path:
    """Extrai um membro preservando seu nome relativo dentro de um diretório."""
    clean = validate_relative_member(member, "membro do ZIP")
    destination = Path(directory).joinpath(*clean.split("/"))
    extract_member(archive, member, destination)
    return destination


def atomic_copy(source: str | Path, destination: str | Path) -> str:
    """Copia um arquivo via temporário e devolve o SHA-256 do destino."""
    source = Path(source)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.parent / (
        f".{destination.name}.{uuid.uuid4().hex}.tmp"
    )
    digest = hashlib.sha256()
    try:
        with open(source, "rb") as reader, open(temporary, "wb") as writer:
            while chunk := reader.read(_CHUNK):
                writer.write(chunk)
                digest.update(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def _collect_purge_path(
    path: Path,
    root: Path,
    files: set[Path],
    directories: set[Path],
) -> None:
    """Adiciona um caminho existente ao plano de purge, sem seguir links."""
    if os.path.islink(path):
        raise PathSecurityError(
            f"O purge não pode remover links simbólicos: {path}"
        )

    resolved = Path(os.path.realpath(path))
    if not is_within(resolved, root):
        raise PathSecurityError(
            f"O purge encontrou um caminho fora do diretório autorizado: "
            f"{path}"
        )

    if resolved.is_dir():
        for current, dirnames, filenames in os.walk(
            resolved, followlinks=False
        ):
            current_path = Path(current)
            safe: list[str] = []
            for name in dirnames:
                candidate = current_path / name
                if candidate.is_symlink():
                    raise PathSecurityError(
                        f"O purge encontrou um link simbólico: {candidate}"
                    )
                safe.append(name)
            dirnames[:] = safe
            directories.add(current_path)
            for name in filenames:
                candidate = current_path / name
                if candidate.is_symlink():
                    raise PathSecurityError(
                        f"O purge encontrou um link simbólico: {candidate}"
                    )
                if candidate.is_file():
                    files.add(candidate)
    elif resolved.is_file():
        files.add(resolved)


def resolve_purge_paths(
    rules: OSRules, env: Mapping[str, str] | None = None
) -> tuple[list[Path], list[Path], list[Path]]:
    """Resolve ``purge`` e devolve (roots, arquivos, diretórios).

    Aceita os mesmos caminhos, pastas e padrões do ``include``. Diretórios vêm
    ordenados do mais profundo para o mais raso. Qualquer link simbólico
    encontrado é rejeitado para impedir exclusões inesperadas.
    """
    roots = [resolve_path(root, env) for root in rules.save_roots]
    files: set[Path] = set()
    directories: set[Path] = set()

    for purge in rules.purge:
        clean = validate_relative_member(purge, "purge")
        for root in roots:
            if _has_wildcard(clean):
                for match in root.glob(clean):
                    # ``**`` também devolve o próprio root; nunca apague o
                    # diretório base inteiro, apenas seu conteúdo.
                    if match == root:
                        continue
                    _collect_purge_path(match, root, files, directories)
                continue

            lexical = root.joinpath(*clean.split("/"))
            if not lexical.exists():
                continue
            _collect_purge_path(lexical, root, files, directories)

    ordered_dirs = sorted(
        directories, key=lambda path: len(path.parts), reverse=True
    )
    return roots, sorted(files), ordered_dirs
