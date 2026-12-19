# Είσοδος εκπαιδευτικού: πραγματική δοκιμή Windows, PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1 (χωρίς ερώτηση ακρόασης).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\teacher_login_live_test.ps1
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
    & $python -m unittest tests.test_accounts tests.test_account_protocol tests.test_teaching_hours tests.test_qt_account -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests εισόδου εκπαιδευτικού'
        exit 1
    }
    & $python tools\teacher_login_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
