@echo off
rem Director (Manager) with GUI. Usage: run-director [extra args]   (PowerShell: .\run-director)
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" tools\run_director.py %*
exit /b %ERRORLEVEL%
