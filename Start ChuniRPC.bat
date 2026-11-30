@echo off
REM Double-click launcher for ChuniRPC (CHUNITHM Mate Discord Rich Presence).
REM Starts the Python client; the client injects chunirpc_hook.dll into
REM chusanApp.exe by itself, so you can start the game before or after this.

setlocal EnableExtensions
cd /d "%~dp0"
title ChuniRPC

set "PY=python"
where python >nul 2>nul
if errorlevel 1 (
    where py >nul 2>nul
    if errorlevel 1 (
        echo [!] Python 3 was not found on PATH.
        echo     Install it from https://www.python.org/downloads/
        echo     and tick "Add python.exe to PATH".
        echo.
        pause
        exit /b 1
    )
    set "PY=py -3"
)

%PY% -c "import requests, pypresence" >nul 2>nul
if errorlevel 1 (
    echo [*] Installing Python dependencies ^(requests, pypresence^)...
    %PY% -m pip install --disable-pip-version-check -q -r requirements.txt
    if errorlevel 1 (
        echo [!] Dependency install failed. Install them manually:
        echo     %PY% -m pip install requests pypresence
        echo.
        pause
        exit /b 1
    )
)

echo [*] Starting ChuniRPC...
%PY% chunirpc.py

echo.
echo [*] ChuniRPC has stopped.
pause
