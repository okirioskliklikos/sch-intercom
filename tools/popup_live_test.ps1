# Ζωντανή ανακοίνωση Α3: παράθυρο ανακοίνωσης στον Client· αυτόματη πραγματική δοκιμή Windows,
# 14 βήματα PASS/FAIL (τυπώνει τον οδηγό OpenGL και την CPU: χωρίς παράθυρο, «Φάσμα», «Απλό»). Προσωρινοί φάκελοι και loopback 127.0.0.1. Το παράθυρο εμφανίζεται στην
# οθόνη: η δοκιμή ανοίγει το Σημειωματάριο και ελέγχει ότι το παράθυρο παίρνει την εστίαση και
# ότι το ✕ δεν το κλείνει όσο παίζει η ανακοίνωση. Μην πατάτε τίποτα όσο
# τρέχει. Στο τέλος ρωτά αν είδατε το animation (-NoEye: παράλειψη).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\popup_live_test.ps1 [-NoEye]
param([switch]$NoEye)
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
    & $python -c "import numpy, miniaudio, PySide6"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπει το numpy. Τρέξτε: .venv\Scripts\python -m pip install numpy'
        exit 1
    }
    & $python -m unittest tests.test_popup tests.test_client_tray tests.test_chimes tests.test_client_install -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests Α3'
        exit 1
    }
    $extra = @()
    if ($NoEye) { $extra += '--no-eye' }
    & $python tools\popup_live_test.py @extra
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
