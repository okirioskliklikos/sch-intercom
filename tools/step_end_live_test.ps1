# «Τέλος βήματος» στα σενάρια (PR 136): αυτόματη πραγματική δοκιμή Windows, 7 βήματα PASS/FAIL.
# Πρώτα τα σχετικά unit tests (χρονοδιάγραμμα, player, Προεπισκόπηση, σελίδα «Σενάρια» με τον
# διακόπτη «ενεργό» και το κουμπί ▶/■), μετά ένας προσωρινός Manager και δύο Clients σε loopback
# 127.0.0.1: μέτρηση βημάτων, έναρξη του Βήματος 2 όταν τελειώσει το 1, «Συνέχεια» → Βήμα 3/3,
# σενάριο χωρίς «Τέλος βήματος» = ένα βήμα. Περίπου 1 λεπτό, χωρίς ερώτηση ακρόασης.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\step_end_live_test.ps1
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
    & $python -c "import miniaudio, av, PySide6"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e ".[gui]"'
        exit 1
    }
    & $python -m unittest tests.test_scenarios_model tests.test_scenario_run tests.test_scenario_viewer tests.test_scenarios_page
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests'
        exit 1
    }
    & $python tools\step_end_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
