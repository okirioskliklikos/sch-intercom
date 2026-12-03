# Καταγραφές υπολογιστών + κωδικός σε πλαίσιο: αυτόματη πραγματική δοκιμή Windows, 9 βήματα PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\logs_computers_live_test.ps1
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
    & $python -m unittest tests.test_logs_computers tests.test_announcement_text tests.test_change_request_director tests.test_security_page tests.test_maintenance tests.test_ui_theme -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests Καταγραφές υπολογιστών'
        exit 1
    }
    & $python tools\logs_computers_live_test.py
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
