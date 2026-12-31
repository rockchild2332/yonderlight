@echo off
REM ============================================================
REM NOTE: This file is intentionally PURE ASCII.
REM Reason (2026-10-06): cmd.exe reads a .bat using the CURRENT code page
REM (GBK/936 here) BEFORE executing any line, so a "chcp 65001" line INSIDE
REM the file is too late -- the whole file is already mis-decoded. UTF-8
REM Chinese glyphs contain byte 0x5C (backslash), which cmd treats as
REM line-continuation: lines get truncated and fragments run as bogus
REM commands. A BOM fixes decoding but breaks "@echo off". => Keep ASCII;.
REM Chinese build notes live in BUILD-NOTES.txt (UTF-8), which cmd never
REM parses.
REM
REM R5-review fix (2026-10-06): the previous ASCII scrub replaced the text
REM of EVERY failure branch with "echo Build OK..." -- 11 of lines sat in
REM `if errorlevel 1 (...) exit errorlevel 1` blocks, so every failure printed
REM SUCCESS. RV11 only counted "errorlevel" occurrences and stayed green.
REM Rule now: failure blocks echo "[FAIL] ..." only; success line appears
REM exactly once, at the very end. Verified by gate RV11b (walks blocks).
REM
REM 2.15: do not rmdir the repo root or xcopy over the live program.
REM This entry runs tools\build_and_install.py: tests, this-round candidate,
REM version check, isolated smoke, then install_candidate CLI.
REM ============================================================
set "NO_PAUSE="
if defined ECHO_WP_NO_PAUSE set "NO_PAUSE=1"
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"
cd /d "%~dp0"

set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if exist "%PY%" (
    set "PY_LAUNCHER="%PY%""
) else (
    set "PY_LAUNCHER=python"
    py -3.14 -c "import sys" >nul 2>&1 && set "PY_LAUNCHER=py -3.14"
)
echo [1/4] checking python launcher...
%PY_LAUNCHER% -c "import sys; assert sys.version_info >= (3,13)" >nul 2>&1
if not "%ERRORLEVEL%"=="0" (
    echo [FAIL] Python 3.14 launcher not found. Install Python or set the path in this bat.
    if not defined NO_PAUSE pause
    exit /b 1
)

echo [2/4] checking build dependencies...
%PY_LAUNCHER% -c "import PIL, PyInstaller, pystray"
if errorlevel 1 (
    echo [FAIL] pillow, PyInstaller or pystray is missing. This script will not install packages.
    if not defined NO_PAUSE pause
    exit /b 1
)

echo [3/4] tests, candidate build, version check, smoke, install...
%PY_LAUNCHER% "%~dp0tools\build_and_install.py"
if errorlevel 1 (
    echo [FAIL] unified build and install failed. Root program was not reported as updated.
    if not defined NO_PAUSE pause
    exit /b 1
)

echo [4/4] checking root program files...
if not exist "%~dp0Yonderlight.exe" (
    echo [FAIL] root EXE missing after install.
    if not defined NO_PAUSE pause
    exit /b 1
)
if not exist "%~dp0_internal" (
    echo [FAIL] _internal folder missing after install.
    if not defined NO_PAUSE pause
    exit /b 1
)

echo.
echo Build OK. Run "Yonderlight.exe" in this folder.
if not defined NO_PAUSE pause
