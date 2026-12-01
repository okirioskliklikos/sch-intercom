# Ζωντανή ανακοίνωση Α1: ήχοι ανακοινώσεων· αυτόματη πραγματική δοκιμή Windows, 13 βήματα PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1. Το τελευταίο βήμα
# παίζει τους τρεις προκαθορισμένους ήχους στα ηχεία και ρωτά αν ακούστηκαν (-NoEar: παράλειψη).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\sounds_live_test.ps1 [-NoEar]
param([switch]$NoEar)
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
    & $python -c "import miniaudio"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπει το miniaudio. Τρέξτε: .venv\Scripts\python -m pip install miniaudio'
        exit 1
    }
    & $python -m unittest tests.test_sounds tests.test_sounds_page tests.test_updates tests.test_updates_page tests.test_backup tests.test_maintenance -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests Α1'
        exit 1
    }
    $extra = @()
    if ($NoEar) { $extra += '--no-ear' }
    & $python tools\sounds_live_test.py @extra
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
