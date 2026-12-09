@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist "main.py" (
    echo [ERRO] main.py nao encontrado.
    echo Execute este arquivo na pasta do Save Manager.
    pause
    exit /b 1
)

if not exist "requirements.txt" (
    echo [ERRO] requirements.txt nao encontrado.
    pause
    exit /b 1
)

set "PYTHON_CMD="

where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=py -3"
)

if not defined PYTHON_CMD (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
        if not errorlevel 1 set "PYTHON_CMD=python"
    )
)

if not defined PYTHON_CMD (
    echo [ERRO] Python 3.11 ou superior nao encontrado.
    echo Instale em https://www.python.org/downloads/ e marque "Add Python to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    if exist ".venv\bin\python" (
        echo [ERRO] A pasta .venv foi criada no Linux.
        echo Apague a pasta .venv e execute este arquivo novamente.
        pause
        exit /b 1
    )

    echo Criando ambiente virtual em .venv ...
    %PYTHON_CMD% -m venv ".venv"
    if errorlevel 1 (
        echo.
        echo [ERRO] Nao foi possivel criar o ambiente virtual.
        pause
        exit /b 1
    )
)

set "VENV_PY=.venv\Scripts\python.exe"

"%VENV_PY%" -c "import PySide6, googleapiclient, google.auth, google_auth_oauthlib, keyring" >nul 2>&1
if errorlevel 1 (
    echo Instalando dependencias. Isso pode demorar na primeira vez...
    "%VENV_PY%" -m pip install --disable-pip-version-check -r "requirements.txt"
    if errorlevel 1 (
        echo.
        echo [ERRO] Falha ao instalar as dependencias.
        pause
        exit /b 1
    )
)

echo Iniciando Save Manager...
"%VENV_PY%" "main.py"
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERRO] O Save Manager terminou com codigo %EXIT_CODE%.
    pause
)

exit /b %EXIT_CODE%
