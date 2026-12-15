# Έλεγχος γραφικών του Client (#125): αυτόματη πραγματική δοκιμή Windows, 11 βήματα PASS/FAIL.
# Προσωρινοί φάκελοι και loopback 127.0.0.1. Πρώτη εκκίνηση με έλεγχο, επόμενη εκκίνηση χωρίς
# έλεγχο, χειροκίνητη επιλογή, ανακοίνωση που σταματά τον έλεγχο, llvmpipe και διεργασία που
# «σκάει» = «Απουσία OpenGL», και σύγκριση CPU του κρυφού ελέγχου με το πραγματικό παράθυρο
# ανακοίνωσης (ανοίγει για ~9 s στο κέντρο της οθόνης). Μην πατάτε τίποτα όσο τρέχει.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\graphics_check_live_test.ps1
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
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e .[gui]'
        exit 1
    }
    & $python -m unittest tests.test_graphics_check tests.test_popup tests.test_client_install -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests ελέγχου γραφικών'
        exit 1
    }
    & $python tools\graphics_check_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
