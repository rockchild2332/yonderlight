@echo off
REM Pure ASCII on purpose (see BUILD-NOTES.txt). One-click test gate.
REM Project root is the folder that contains this script.
REM Runs tools\verify_release.py (all tests\test_*.py). Log -> test_log.txt
REM verify_release isolates APPDATA and WP_DATA_DIR per test script.
setlocal
cd /d "%~dp0"
if errorlevel 1 (
    echo [FAIL] cannot enter project folder: %~dp0
    exit /b 1
)
set "LOG=%~dp0test_log.txt"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if exist "%PY%" (
    set "PY_LAUNCHER="%PY%""
) else (
    set "PY_LAUNCHER=python"
    py -3.14 -c "import sys" >nul 2>&1 && set "PY_LAUNCHER=py -3.14"
)

echo Running tests, please wait. Do not click the test windows...
echo == RUN START %DATE% %TIME% == > "%LOG%"
echo PROJ=%~dp0 >> "%LOG%"
echo PY_LAUNCHER=%PY_LAUNCHER% >> "%LOG%"
%PY_LAUNCHER% -c "import sys,PIL;assert sys.version_info >= (3,13);print('python',sys.version);print('pillow',PIL.__version__)" >> "%LOG%" 2>&1
if not "%ERRORLEVEL%"=="0" (
    echo [FAIL] python launcher or pillow not available >> "%LOG%"
    echo [FAIL] python launcher or pillow not available
    echo Done. rc=1  Log: %LOG%
    exit /b 1
)

echo. >> "%LOG%"
echo ===== tools\verify_release.py ===== >> "%LOG%"
%PY_LAUNCHER% tools\verify_release.py >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
echo ===== verify_release exit code: %RC% ===== >> "%LOG%"

echo == ALL DONE %DATE% %TIME% rc=%RC% == >> "%LOG%"
echo Done. rc=%RC%  Log: %LOG%
exit /b %RC%
