# Αυτόματη πραγματική δοκιμή: Εφέ φάσματος των σεναρίων ως βίντεο WebM του Manager (PR 124).
# Πρώτα τα unit tests (tests.test_spectrum_video, tests.test_scenario_window), μετά 10 βήματα:
# φτιάχνει πραγματικά βίντεο (Κόκκινο-πορτοκαλί · Υψηλή, δικό σας χρώμα) σε ξεχωριστή διεργασία
# όπως ο Manager, ελέγχει μορφή/μέγεθος/loop, τα βάζει σε σενάριο και στον κατάλογο των Clients
# και τα παίζει στην πραγματική σκηνή (και την ώρα της ζωντανής ανακοίνωσης). Τυπώνει χρόνο,
# MB, ms ανά καρέ και CPU. Χωρίς ήχο και δίκτυο· περίπου 2–4 λεπτά.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\spectrum_video_live_test.ps1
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
    & $python -m unittest tests.test_spectrum_video tests.test_scenario_window -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests εφέ φάσματος/σκηνής"; exit 1 }
    & $python tools\spectrum_video_live_test.py
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
