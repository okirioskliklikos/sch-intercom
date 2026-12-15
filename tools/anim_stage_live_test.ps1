# Αυτόματη πραγματική δοκιμή: κινούμενες εικόνες (GIF/WebM) στην πραγματική σκηνή σεναρίου.
# Πρώτα τα unit tests (tests.test_anim_decode, tests.test_scenario_window), μετά 6 βήματα: η
# σκηνή ανοίγει για λίγο σε παράθυρο 1024×576 και παίζει WebM, GIF, κείμενο και Εφέ φάσματος σε
# πραγματικό χρόνο (καρέ, καθυστερήσεις, CPU), στενεύει όπως στη ζωντανή ανακοίνωση, σταματά
# (τερματισμός νημάτων) και δείχνει το πρώτο καρέ αρχείου που δεν παίζει. Χωρίς ήχο και δίκτυο.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\anim_stage_live_test.ps1 [-File bear.webm]
param([string]$File = "")
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $root
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
try {
    if (Test-Path (Join-Path $root ".venv\Scripts\python.exe")) {
        $python = Join-Path $root ".venv\Scripts\python.exe"
    } else {
        $python = "python"
    }
    & $python -m unittest tests.test_anim_decode tests.test_scenario_window -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests σκηνής/αποκωδικοποίησης"; exit 1 }
    if ($File -ne "") {
        & $python tools\anim_stage_live_test.py --file $File
    } else {
        & $python tools\anim_stage_live_test.py
    }
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
