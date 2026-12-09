#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

fail() {
    printf '\n[ERRO] %s\n' "$1" >&2
    exit 1
}

[ -f main.py ] || fail "main.py não encontrado. Execute este arquivo na pasta do Save Manager."
[ -f requirements.txt ] || fail "requirements.txt não encontrado."

find_python() {
    local candidate
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
                printf '%s' "$candidate"
                return 0
            fi
        fi
    done
    return 1
}

PYTHON_BIN="$(find_python)" || fail "Python 3.11 ou superior não encontrado. Instale o Python 3 e tente novamente."

if [ ! -x ".venv/bin/python" ]; then
    if [ -f ".venv/Scripts/python.exe" ]; then
        fail "A pasta .venv foi criada no Windows. Apague a pasta .venv e execute este arquivo novamente."
    fi

    printf 'Criando ambiente virtual em .venv ...\n'
    "$PYTHON_BIN" -m venv .venv || fail "Não foi possível criar o ambiente virtual."
fi

VENV_PY=".venv/bin/python"

if ! "$VENV_PY" -c 'import PySide6, googleapiclient, google.auth, google_auth_oauthlib, keyring' >/dev/null 2>&1; then
    printf 'Instalando dependências. Isso pode demorar na primeira vez...\n'
    "$VENV_PY" -m pip install --disable-pip-version-check -r requirements.txt || fail "Falha ao instalar as dependências."
fi

printf 'Iniciando Save Manager...\n'
exec "$VENV_PY" main.py
