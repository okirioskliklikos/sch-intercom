# Διορθώσεις σεναρίων μετά το review της 10/12/2026: αυτόματη πραγματική δοκιμή Windows,
# 9 βήματα PASS/FAIL. Πρώτα τα σχετικά unit tests, μετά ένας προσωρινός Manager και δύο Clients
# σε loopback 127.0.0.1: παλιά έκδοση σεναρίου στον Client, κρασάρισμα Manager ενώ οι Clients
# περιμένουν «Συνέχεια», αναφορά αρχείων μετά την επανεκκίνηση, σενάρια χωρίς αποδέκτες,
# προγραμματισμένα κατά τη ζωντανή ανακοίνωση (έως ~80 s αναμονή). Χωρίς ερώτηση ακρόασης.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\scenario_fixes_live_test.ps1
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
    & $python -c "import miniaudio, PIL, PySide6"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e ".[gui]"'
        exit 1
    }
    & $python -m unittest tests.test_scenario_scheduler tests.test_scenario_run tests.test_scenario_media tests.test_scenarios_model tests.test_confirm tests.test_security_page tests.test_logs_computers
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests'
        exit 1
    }
    & $python tools\scenario_fixes_live_test.py
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
