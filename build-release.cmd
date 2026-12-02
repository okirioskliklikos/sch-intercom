@echo off
rem One Client file for first install and update.
rem Usage: build-release <signing-key.pem> [version]   (PowerShell: .\build-release ...)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\build_client.ps1" %*
exit /b %ERRORLEVEL%
