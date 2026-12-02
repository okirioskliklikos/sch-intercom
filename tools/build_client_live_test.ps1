# Αυτόματη δοκιμή της εντολής build-client (10 βήματα, PASS/FAIL/SKIP και σύνολο).
# Πρώτα τα unit tests, μετά: σύνταξη/λάθη, πραγματικό build-client.cmd με δοκιμαστικό
# πιστοποιητικό (έκδοση 0.0.99), setup.exe χωρίς pem δίπλα του, αθόρυβη εγκατάσταση σε
# προσωρινό φάκελο, /MANAGERCERT= υπερισχύει, απεγκατάσταση. Η πραγματική εγκατάσταση και
# ταυτότητα δεν αγγίζονται. Τέλος, το run-director (--help). Χρειάζεται internet και Inno Setup 7 ή 6. Δεν χρειάζεται admin.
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
    & $python -m unittest tests.test_build_client tests.test_run_director tests.test_client_build_check tests.test_ps1_encoding -v
    if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: unit tests build-client"; exit 1 }
    & $python tools\build_client_live_test.py @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
