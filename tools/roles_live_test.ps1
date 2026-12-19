# Αυτόματη πραγματική δοκιμή: Μηνύματα → ρόλοι εκπαιδευτικών (4ο κομμάτι).
# Πρώτα τα unit tests (tests.test_teacher_roles, tests.test_teachers, tests.test_students),
# μετά 14 βήματα με το πραγματικό παράθυρο Director: κάρτα «Ρόλοι εκπαιδευτικών» με 13
# ρόλους, ρόλοι στους διαλόγους και στη στήλη «Τμήμα · Ρόλοι» (+N), κρυπτογραφημένα και
# μετά από επανεκκίνηση (DPAPI), φίλτρο ρόλων, Διαχείριση ρόλων (νέος, διπλό όνομα,
# μετονομασία, διαγραφή), προτάσεις ρόλων στην εισαγωγή από .data, κλείδωμα.
# Μόνο προσωρινός φάκελος, χωρίς δίκτυο και Client. Θα ανοίξει για λίγο το παράθυρο.
# Στιγμιότυπα: %USERPROFILE%\sch-intercom-test-screens\roloi*.png.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\roles_live_test.ps1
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
    & $python -m unittest tests.test_teacher_roles tests.test_teachers tests.test_students -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests ρόλων/Εκπαιδευτικών/Μαθητών"; exit 1 }
    & $python tools\roles_live_test.py
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
