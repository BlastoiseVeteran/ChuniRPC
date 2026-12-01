@echo off

setlocal
cd /d "%~dp0"

if not defined CHUNIRPC_GENERATOR set "CHUNIRPC_GENERATOR=Visual Studio 17 2022"

set "CMAKE="
where cmake >nul 2>nul
if not errorlevel 1 set "CMAKE=cmake"
if defined CMAKE goto :have_cmake

REM Fall back to the CMake bundled with Visual Studio if necessary.
for /f "usebackq tokens=*" %%I in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath 2^>nul`) do (
    if exist "%%I\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" (
        set "CMAKE=%%I\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
    )
)
if defined CMAKE goto :have_cmake

echo [!] cmake.exe not found.
set "FAILED=1"
goto :finish

:have_cmake
echo [*] Using "%CMAKE%"
echo [*] Configuring (Win32)...
"%CMAKE%" -S . -B build -G "%CHUNIRPC_GENERATOR%" -A Win32
if errorlevel 1 goto :build_failed

echo [*] Building Release...
"%CMAKE%" --build build --config Release
if errorlevel 1 goto :build_failed

echo.
echo [+] Built successfully!
goto :finish

:build_failed
echo.
echo [!] Failed! See output for more details.
set "FAILED=1"

:finish
if "%~1"=="" pause
if defined FAILED exit /b 1
endlocal
exit /b 0
