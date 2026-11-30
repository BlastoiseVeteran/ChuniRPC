@echo off
REM Deploy ChuniRPC to another install's bin\rpc folder.
REM
REM usage: deploy.bat "K:\Arcade Games\Chunithm\X-VERSE-X\SDHD 2.47\bin\rpc"
REM
REM The DLL auto-detects the game version by image size, so one deployment works
REM in every supported install. An existing config.ini is left untouched.

setlocal
if "%~1"=="" (
    echo usage: deploy.bat "path\to\bin\rpc"
    exit /b 1
)

set "SRC=%~dp0"
set "DST=%~1"
if not exist "%DST%" mkdir "%DST%"

copy /y "%SRC%chunirpc.py" "%DST%\chunirpc.py" >nul
copy /y "%SRC%requirements.txt" "%DST%\requirements.txt" >nul
copy /y "%SRC%Start ChuniRPC.bat" "%DST%\Start ChuniRPC.bat" >nul
copy /y "%SRC%README.md" "%DST%\README.md" >nul
copy /y "%SRC%chunirpc_inject.exe" "%DST%\chunirpc_inject.exe" >nul

REM Prefer the fresh build output over the copy in the repo root.
set "DLL=%SRC%dll\build\Release\chunirpc_hook.dll"
if exist "%DLL%" goto :have_dll
set "DLL=%SRC%chunirpc_hook.dll"
:have_dll
copy /y "%DLL%" "%DST%\chunirpc_hook.dll" >nul 2>nul
if errorlevel 1 (
    copy /y "%DLL%" "%DST%\chunirpc_hook.dll.next" >nul 2>nul
    if errorlevel 1 (
        echo [!] Could not copy the DLL - close the game and retry.
        exit /b 1
    )
    echo [!] DLL was in use - staged as .next, applied on the next game start.
)

if not exist "%DST%\config.ini" (
    copy /y "%SRC%configexample.ini" "%DST%\config.ini" >nul
    echo [+] Created a default config.ini in "%DST%"
)

echo [+] Deployed to "%DST%"
