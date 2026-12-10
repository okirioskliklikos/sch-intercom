$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..")
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try {
    $python = "python"
    if (Test-Path ".venv\Scripts\python.exe") { $python = ".venv\Scripts\python.exe" }
    & $python -m tools.manager_tray_live_test
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
