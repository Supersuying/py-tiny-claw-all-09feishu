@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

rem Prefer the interpreter that already has the deps installed (Anaconda).
rem If that path does not exist, fall back to "python" on PATH.
set "PY=D:\ProgramFiles\Anaconda\python.exe"
if not exist "%PY%" set "PY=python"

echo ============================================
echo   py-tiny-claw  Offline Self-Check
echo   no network / no LLM / 0 token
echo ============================================
echo.
echo [1/2] test_feishu.py  - Reporter + FeishuBot + FeishuReporter
"%PY%" test_feishu.py
echo.
echo [2/2] test_terminal.py - TerminalReporter + run_terminal
"%PY%" test_terminal.py
echo.
pause
