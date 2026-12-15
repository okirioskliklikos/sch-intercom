# Αυτόματη πραγματική δοκιμή: εισαγωγή αρχείων σεναρίων στον Manager (Qt + FFmpeg, χωρίς Pillow).
# Πρώτα τα unit tests (tests.test_scenarios_model, tests.test_scenario_window), μετά 10 βήματα
# με την πραγματική αποθήκη σεναρίων σε προσωρινό φάκελο: φωτογραφία με EXIF, PNG με διαφάνεια,
# WebM και GIF χωρίς αλλαγή, απορρίψεις (WebP, κινούμενο PNG, > 1920 px, χαλασμένο), όρια
# 15/10/80 MB, εξαγωγή/εισαγωγή .sics, αναπαραγωγή του WebM. Χωρίς ήχο, δίκτυο και παράθυρα.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\media_import_live_test.ps1 [-File bear.webm]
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
    & $python -m unittest tests.test_scenarios_model tests.test_scenario_window
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests εισαγωγής/σκηνής"; exit 1 }
    if ($File -ne "") {
        & $python tools\media_import_live_test.py --file $File
    } else {
        & $python tools\media_import_live_test.py
    }
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
