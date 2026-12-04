# Διορθώσεις δοκιμής Win10/Win11 (4/12/2026): αυτόματη πραγματική δοκιμή Windows, 8 βήματα PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\win_fixes_live_test.ps1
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
    & $python -m unittest tests.test_win_fixes tests.test_client_tray tests.test_announcement_text tests.test_popup tests.test_security_page tests.test_registry_sync tests.test_client_install -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests διορθώσεων Win10/Win11'
        exit 1
    }
    & $python tools\win_fixes_live_test.py
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
