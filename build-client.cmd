@echo off
rem setup.exe of the Client with the Manager certificate inside.
rem Usage: build-client C:\certs\manager-ca.pem 1.0.1   (PowerShell: .\build-client ...)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\build_client.ps1" %*
exit /b %ERRORLEVEL%
