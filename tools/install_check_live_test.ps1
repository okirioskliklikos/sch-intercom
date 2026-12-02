# Δ: αυτόματη πραγματική δοκιμή του ελέγχου του εγκαταστάτη (install-check.ps1), 12 βήματα.
# Πραγματικός Manager σε προσωρινό φάκελο και loopback 127.0.0.1 (θύρες 516xx)·
# δεν χρειάζεται Inno Setup και δεν αγγίζει την εγκατάσταση του Client.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\install_check_live_test.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $root
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
try {
    if (Test-Path (Join-Path $root '.venv\Scripts\python.exe')) {
        $python = Join-Path $root '.venv\Scripts\python.exe'
    } else {
        $python = 'python'
    }
    & $python -m unittest tests.test_build_client tests.test_client_install tests.test_ps1_encoding
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: έλεγχοι εγκαταστάτη (unittest)'
        exit 1
    }
    & $python tools\install_check_live_test.py
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
