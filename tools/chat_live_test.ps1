# Συζητήσεις: πραγματική δοκιμή Windows, PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1 (χωρίς ερώτηση ακρόασης).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\chat_live_test.ps1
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
    & $python -m unittest tests.test_chats tests.test_chat_protocol tests.test_qt_chat -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests Συζητήσεων'
        exit 1
    }
    & $python tools\chat_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
