# Ένταση ανακοινώσεων από τις Ρυθμίσεις → Ήχοι του Manager· αυτόματη πραγματική δοκιμή Windows,
# 11 βήματα PASS/FAIL. Προσωρινοί φάκελοι και loopback 127.0.0.1. Μετρά με pycaw την κύρια
# ένταση των Windows κατά την ανακοίνωση (95%, 60%, 80%) και την επαναφέρει στο τέλος.
# Κατά τη δοκιμή οι άλλες εφαρμογές σιγούν σε κάθε ανακοίνωση (όπως στην πράξη).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\announcement_volume_live_test.ps1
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
    & $python -c "import pycaw, miniaudio"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπει το pycaw ή το miniaudio. Τρέξτε: .venv\Scripts\python -m pip install pycaw miniaudio'
        exit 1
    }
    & $python -m unittest tests.test_announcement_volume_setting tests.test_announcement_volume tests.test_audio_policy_worker tests.test_sounds tests.test_sounds_page tests.test_security_page -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests έντασης ανακοινώσεων'
        exit 1
    }
    & $python tools\announcement_volume_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
