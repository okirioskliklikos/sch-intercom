# Αυτόματη πραγματική δοκιμή: Μηνύματα, 1ο κομμάτι (υποδομή).
# Πρώτα τα unit tests (tests.test_messages), μετά 15 βήματα με το πραγματικό παράθυρο
# Director: ενεργοποίηση με κωδικό, κρυπτογραφημένο αρχείο, κλειδί DPAPI, κλείδωμα
# σελίδας (λάθος κωδικός, 4 λεπτά, «Κλείδωμα»), αλλαγή κωδικού, επανεκκίνηση,
# απενεργοποίηση/επανενεργοποίηση. Μόνο προσωρινός φάκελος, χωρίς δίκτυο και Client.
# Θα ανοίξει για λίγο το παράθυρο. Στιγμιότυπα: %USERPROFILE%\sch-intercom-test-screens.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\messages_live_test.ps1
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
    & $python -m unittest tests.test_messages -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests Μηνυμάτων"; exit 1 }
    & $python tools\messages_live_test.py
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
