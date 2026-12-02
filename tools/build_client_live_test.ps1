# Αυτόματη δοκιμή της εντολής build-release (9 βήματα, PASS/FAIL/SKIP και σύνολο).
# Πρώτα τα unit tests, μετά: λάθη σύνταξης, πραγματικό build-release.cmd με έκδοση 0.0.99 και
# κλειδί δοκιμής, ένα αρχείο .exe που (α) ξεκινά τον εγκαταστάτη, (β) εγκαθίσταται αθόρυβα σε
# προσωρινό φάκελο, (γ) γίνεται δεκτό στην «Εισαγωγή» του Manager, και τέλος run-manager.
# Η πραγματική εγκατάσταση, η ταυτότητα και η κατάσταση του build-release δεν αγγίζονται.
# Χρειάζεται internet και Inno Setup 7 ή 6. Δεν χρειάζεται admin.
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\build_client_live_test.ps1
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
    & $python -m unittest tests.test_build_client tests.test_run_manager tests.test_client_build_check tests.test_ps1_encoding -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests build-release"; exit 1 }
    & $python tools\build_client_live_test.py @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
