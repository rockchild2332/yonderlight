@echo off
chcp 65001 >nul
REM 免打包直接跑源码调试（改完 src\ 双击这里立即看效果）
REM
REM 自动化用法：set ECHO_WP_NO_PAUSE=1 && 调试运行.bat
REM 或 调试运行.bat --no-pause   （跳过末尾 pause，避免非交互调用永久挂起）
cd /d "%~dp0src"

REM 解释器定位：写法与 打包EXE.bat 同款。
REM ⚠️ 旧写法 `if not exist "%PY%" set "PY=py -3.14"` 是错的：它把带空格的
REM    "py -3.14" 塞进 PY，而下一行是 "%PY%" wallpaper_picker_gui.py ——
REM    cmd 会把整串当成一个含空格的可执行名，报"不是内部或外部命令"。
REM    正确做法是用**独立变量**承载"解释器 + 参数"这个二元组。
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" (
    set "PY_LAUNCHER=%PY%"
) else (
    py -3.14 -c "import sys" >nul 2>&1
    if not errorlevel 1 (set "PY_LAUNCHER=py -3.14") else (set "PY_LAUNCHER=python")
)
%PY_LAUNCHER% -c "import sys; assert sys.version_info >= (3,13)" >nul 2>&1
if not "%ERRORLEVEL%"=="0" (
    echo [错误] 找不到可用的 Python 解释器。
    echo        写死的路径不存在，且 py -3.14 / python 都调不起来。
    echo        请先安装 Python 3.14，或修改本脚本的 PY 路径。
    set "NO_PAUSE="
    if not defined ECHO_WP_NO_PAUSE pause
    exit /b 1
)

set "NO_PAUSE="
if defined ECHO_WP_NO_PAUSE set "NO_PAUSE=1"
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"

%PY_LAUNCHER% wallpaper_picker_gui.py
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo [调试结束] 退出码 %RC%
if not defined NO_PAUSE pause
exit /b %RC%
