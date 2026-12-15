# Αυτόματη πραγματική δοκιμή: αποκωδικοποίηση κινούμενων εικόνων σεναρίων με FFmpeg/PyAV.
# Πρώτα τα unit tests (tests.test_anim_decode), μετά 13 βήματα: αυτοέλεγχος FFmpeg (DLL,
# decoders/encoders, διαφάνεια, GIF με μεταβλητές διάρκειες, μικρότερο αντίγραφο WebM, λούπες,
# ακύρωση, κατεστραμμένο αρχείο) και μετρήσεις ταχύτητας σε 960×528. Μόνο προσωρινός φάκελος.
# Χρειάζεται το PyAV στο .venv: .venv\Scripts\python -m pip install "av>=19"
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\anim_decode_live_test.ps1 [-File bear.webm]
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
    & $python -m unittest tests.test_anim_decode -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests αποκωδικοποίησης"; exit 1 }
    if ($File -ne "") {
        & $python tools\anim_decode_live_test.py --file $File
    } else {
        & $python tools\anim_decode_live_test.py
    }
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
