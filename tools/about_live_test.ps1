# Αυτόματη πραγματική δοκιμή: εικονίδιο στο παράθυρο ανακοίνωσης με κείμενο και σελίδες
# «Πληροφορίες» (Client και Manager → Ρυθμίσεις). Πρώτα τα unit tests, μετά 11 βήματα με τα
# πραγματικά παράθυρα στην οθόνη σας· στο τέλος ερώτηση αν τα στιγμιότυπα φαίνονται σωστά.
# Δεν χρειάζεται Manager, δίκτυο ή μικρόφωνο· δεν αγγίζει την εγκατάσταση.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\about_live_test.ps1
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
    & $python -m unittest tests.test_third_party -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests εικονιδίων/Πληροφοριών"; exit 1 }
    & $python tools\about_live_test.py @args
    $status = $LASTEXITCODE
    if ($status -ne 0) { exit $status }
    exit 0
} finally {
    Pop-Location
}
