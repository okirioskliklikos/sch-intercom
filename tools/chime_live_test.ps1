# Ζωντανή ανακοίνωση Α2: ήχοι έναρξης/λήξης· αυτόματη πραγματική δοκιμή Windows, 10 βήματα PASS/FAIL.
# Χρησιμοποιεί αποκλειστικά προσωρινούς φακέλους και loopback 127.0.0.1. Το τελευταίο βήμα
# παίζει μία ανακοίνωση (ήχος, τόνος, ήχος) στα ηχεία και ρωτά αν ακούστηκε (-NoEar: παράλειψη).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\chime_live_test.ps1 [-NoEar]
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
    & $python -m unittest tests.test_chimes tests.test_sounds tests.test_sounds_page tests.test_director_microphone tests.test_director_qt_gui tests.test_announcement_volume -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests Α2'
        exit 1
    }
    $extra = @()
    if ($NoEar) { $extra += '--no-ear' }
    & $python tools\chime_live_test.py @extra
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
