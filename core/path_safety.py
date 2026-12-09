"""Validação e resolução segura de caminhos.

Regras principais (AGENTS.md, seção 8.4):

- caminhos configurados podem usar variáveis de ambiente e ``~``;
- o caminho real precisa estar contido no caminho real de um ``save_root``;
- membros do ZIP não podem ser absolutos nem conter ``..``;
- links simbólicos que escapem do diretório autorizado são rejeitados.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable, Mapping

_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")
_VARIABLE = re.compile(
    r"%([A-Za-z_][A-Za-z0-9_]*)%"
    r"|\$\{([A-Za-z_][A-Za-z0-9_]*)\}"
    r"|\$([A-Za-z_][A-Za-z0-9_]*)"
)


class PathSecurityError(ValueError):
    """Caminho inválido ou fora dos diretórios autorizados."""


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise PathSecurityError(f"{field} deve ser texto.")
    text = value.strip()
    if not text:
        raise PathSecurityError(f"{field} não pode ser vazio.")
    if "\x00" in text:
        raise PathSecurityError(f"{field} contém caractere nulo.")
    return text


def _expand_variables(value: str, env: Mapping[str, str]) -> str:
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2) or match.group(3)
        assert name is not None
        if name not in env:
            missing.append(name)
            return match.group(0)
        return env[name]

    expanded = _VARIABLE.sub(replace, value)
    if missing:
        names = ", ".join(sorted(set(missing)))
        raise PathSecurityError(f"Variável de ambiente não definida: {names}")
    return expanded


def is_absolute_template(value: str) -> bool:
    """Indica se o texto é absoluto ou começa com variável/atalho de usuário."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or "\x00" in text:
        return False
    if text.startswith(("/", "\\", "~")):
        return True
    if _WINDOWS_DRIVE.match(text):
        return True
    return bool(_VARIABLE.match(text))


def expand_path(value: str, env: Mapping[str, str] | None = None) -> Path:
    """Expande variáveis e ``~`` e devolve um caminho absoluto (sem resolver links)."""
    text = _require_text(value, "caminho")
    environment = os.environ if env is None else env
    expanded = _expand_variables(text, environment)
    expanded = os.path.expanduser(expanded)
    return Path(os.path.abspath(expanded))


def resolve_path(value: str, env: Mapping[str, str] | None = None) -> Path:
    """Expande e resolve o caminho real, incluindo links simbólicos."""
    return Path(os.path.realpath(expand_path(value, env)))


def is_within(path: str | Path, root: str | Path) -> bool:
    """Verifica contenção por componente de caminho, não por prefixo de texto."""
    path_real = os.path.realpath(os.fspath(path))
    root_real = os.path.realpath(os.fspath(root))
    try:
        common = os.path.commonpath([path_real, root_real])
    except ValueError:
        # Caminhos em unidades/drives diferentes no Windows.
        return False
    return os.path.normcase(common) == os.path.normcase(root_real)


def ensure_within(path: str | Path, roots: Iterable[str | Path]) -> Path:
    """Devolve o caminho real se estiver contido em algum dos roots."""
    path_real = Path(os.path.realpath(os.fspath(path)))
    roots = list(roots)
    for root in roots:
        if is_within(path_real, root):
            return path_real
    if not roots:
        raise PathSecurityError("Nenhum diretório autorizado foi configurado.")
    raise PathSecurityError(
        f"Caminho fora dos diretórios autorizados: {os.fspath(path)}"
    )


def validate_relative_member(member: str, field: str = "membro do ZIP") -> str:
    """Valida um caminho relativo (membro de ZIP, include ou purge)."""
    text = _require_text(member, field)
    normalized = text.replace("\\", "/")
    if normalized.startswith("/"):
        raise PathSecurityError(f"{field} não pode ser absoluto: {member!r}")
    if _WINDOWS_DRIVE.match(normalized):
        raise PathSecurityError(f"{field} não pode conter unidade: {member!r}")

    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts:
        raise PathSecurityError(f"{field} não pode ser vazio: {member!r}")
    if any(part == ".." for part in parts):
        raise PathSecurityError(
            f"{field} não pode conter '..': {member!r}"
        )
    return "/".join(parts)


def resolve_member(member: str, root: str | Path) -> Path:
    """Resolve um membro relativo dentro de um root, bloqueando escapes."""
    clean = validate_relative_member(member)
    root_real = Path(os.path.realpath(os.fspath(root)))
    target = root_real.joinpath(*clean.split("/"))
    target_real = Path(os.path.realpath(target))
    if not is_within(target_real, root_real):
        raise PathSecurityError(
            f"Membro escapa do diretório autorizado: {member!r}"
        )
    return target_real


def validate_configured_path(value: str, field: str = "caminho") -> str:
    """Valida um caminho configurado pelo usuário (root ou destino)."""
    text = _require_text(value, field)
    if not is_absolute_template(text):
        raise PathSecurityError(
            f"{field} deve ser absoluto ou começar com variável de ambiente: "
            f"{text!r}"
        )
    return text
