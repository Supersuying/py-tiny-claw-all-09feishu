@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

rem RUN_MODE is read from cmd\claw\main.py
rem   "feishu"   -> need DEEPSEEK_API_KEY + FEISHU_APP_ID + FEISHU_APP_SECRET
rem   "terminal" -> need DEEPSEEK_API_KEY only
rem Prefer the interpreter that already has the deps installed (Anaconda).
set "PY=D:\ProgramFiles\Anaconda\python.exe"
if not exist "%PY%" set "PY=python"

echo ============================================
echo   py-tiny-claw
echo   Press Ctrl+C to stop
echo ============================================
echo.
"%PY%" cmd\claw\main.py
echo.
echo Exited. If there are errors above, see README.md
pause
