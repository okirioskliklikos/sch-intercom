# Αυτόματη πραγματική δοκιμή: μικρότερα αντίγραφα κινούμενων εικόνων στον Client (docs/scenarios.md §3.5).
# Πρώτα τα unit tests (tests.test_anim_derive, tests.test_scenario_media), μετά 8 βήματα με τον
# πραγματικό φάκελο σεναρίων του Client σε προσωρινό φάκελο και σκηνή στο μέγεθος του
# παραθύρου σεναρίου αυτής της οθόνης: δημιουργία, σύγκριση, αναπαραγωγή, διακοπή από
# ανακοίνωση, αντικατάσταση, διαγραφή, GIF. Χωρίς ήχο και δίκτυο.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\anim_derive_live_test.ps1 [-File bear.webm]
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
    & $python -m unittest tests.test_anim_derive tests.test_scenario_media
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests αντιγράφων"; exit 1 }
    if ($File -ne "") {
        & $python tools\anim_derive_live_test.py --file $File
    } else {
        & $python tools\anim_derive_live_test.py
    }
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
