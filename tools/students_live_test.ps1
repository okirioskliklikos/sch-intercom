# Αυτόματη πραγματική δοκιμή: Μηνύματα → Μαθητές και εισαγωγή .data / CSV (3ο κομμάτι).
# Πρώτα τα unit tests (tests.test_students, tests.test_teachers, tests.test_messages), μετά
# 16 βήματα με το πραγματικό παράθυρο Director: εισαγωγή μαθητών από CSV του myschool
# (Windows-1253), από κρυπτογραφημένο .data του sch-apps (μόνο ανάγνωση, λάθος/σωστός
# κωδικός, «ένα κλικ» για όλη την ομάδα), νέος/επεξεργασία/διαγραφή μαθητή, αναζήτηση,
# εκπαιδευτικοί από .data και CSV με λίστα 8ψήφιων κωδικών, «Τμήμα χωρίς εκπαιδευτικό»,
# επανεκκίνηση (DPAPI) και κλείδωμα με ανοιχτό διάλογο.
# Μόνο προσωρινός φάκελος και φανταστικά ονόματα, χωρίς δίκτυο. Θα ανοίξει για λίγο το παράθυρο.
# Στιγμιότυπα: %USERPROFILE%\sch-intercom-test-screens\mathites*.png, eisagogi*.png.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\students_live_test.ps1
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
    & $python -m unittest tests.test_students tests.test_teachers tests.test_messages -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests Μαθητών/Εκπαιδευτικών/Μηνυμάτων"; exit 1 }
    & $python tools\students_live_test.py
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
