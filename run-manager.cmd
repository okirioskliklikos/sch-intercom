@echo off
rem Manager with GUI. Usage: run-manager [extra args]   (PowerShell: .\run-manager)
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" tools\run_manager.py %*
exit /b %ERRORLEVEL%
