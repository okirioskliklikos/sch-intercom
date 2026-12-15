param([Parameter(Mandatory=$true)][string]$Tree)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
& $python (Join-Path $PSScriptRoot 'client_installer_live_test.py') --tree $Tree
exit $LASTEXITCODE
