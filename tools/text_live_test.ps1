# Ζωντανή ανακοίνωση Α4: κείμενο και «Καταγραφές»· αυτόματη πραγματική δοκιμή Windows, 10 βήματα PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1 (χωρίς ερώτηση ακρόασης).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\text_live_test.ps1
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
    & $python -m unittest tests.test_announcement_text tests.test_chimes tests.test_backup tests.test_director_qt_gui tests.test_popup tests.test_client_tray -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests Α4'
        exit 1
    }
    & $python tools\text_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
