# Αυτόματη πραγματική δοκιμή: Μηνύματα → Εκπαιδευτικοί (2ο κομμάτι).
# Πρώτα τα unit tests (tests.test_teachers, tests.test_messages), μετά 13 βήματα με το
# πραγματικό παράθυρο Director: νέος εκπαιδευτικός (όνομα χρήστη, 8ψήφιος κωδικός),
# κρυπτογραφημένο αρχείο με hash, επανεκκίνηση (DPAPI), ένας ανά τμήμα, μοναδικό όνομα
# χρήστη, επεξεργασία, νέος κωδικός, απενεργοποίηση, διαγραφή, κλείδωμα σελίδας.
# Μόνο προσωρινός φάκελος, χωρίς δίκτυο και Client. Θα ανοίξει για λίγο το παράθυρο.
# Στιγμιότυπα: %USERPROFILE%\sch-intercom-test-screens\ekpaideutikoi*.png.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\teachers_live_test.ps1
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
    & $python -m unittest tests.test_teachers tests.test_messages -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests Εκπαιδευτικών/Μηνυμάτων"; exit 1 }
    & $python tools\teachers_live_test.py
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
