@echo off
REM Builds chunirpc_hook.dll and chunirpc_inject.exe as Win32/x86 and copies
REM them to ..\ (chusanApp.exe is a 32-bit process, so the toolset is pinned).
REM
REM Double-click to build (the window pauses at the end). From a shell, pass any
REM argument, e.g.  build.bat --no-pause
REM
REM Override the generator with:  set CHUNIRPC_GENERATOR=Visual Studio 16 2019

setlocal
cd /d "%~dp0"

if not defined CHUNIRPC_GENERATOR set "CHUNIRPC_GENERATOR=Visual Studio 17 2022"

set "CMAKE="
where cmake >nul 2>nul
if not errorlevel 1 set "CMAKE=cmake"
if defined CMAKE goto :have_cmake

REM Fall back to the CMake bundled with Visual Studio.
for /f "usebackq tokens=*" %%I in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath 2^>nul`) do (
    if exist "%%I\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" (
        set "CMAKE=%%I\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
    )
)
if defined CMAKE goto :have_cmake

echo [!] cmake.exe not found. Install CMake or Visual Studio's C++ workload.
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
echo [+] Build complete.
echo     DLL:    %~dp0..\chunirpc_hook.dll
echo     Loader: %~dp0..\chunirpc_inject.exe
echo     Install the Python deps with:  pip install requests pypresence
goto :finish

:build_failed
echo.
echo [!] Build FAILED - see the errors above.
set "FAILED=1"

:finish
if "%~1"=="" pause
if defined FAILED exit /b 1
endlocal
exit /b 0
