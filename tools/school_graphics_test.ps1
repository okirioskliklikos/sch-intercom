# Βήμα 6: μετρήσεις γραφικών στον υπολογιστή που τρέχει, 13 βήματα PASS/FAIL, ~8 λεπτά.
# Προσωρινοί φάκελοι και loopback 127.0.0.1: ένας Manager με δοκιμαστικό τόνο και ένας Client.
# Ανοίγουν παράθυρα ανακοίνωσης και σεναρίου στην οθόνη και ακούγονται ήχοι· μην πατάτε τίποτα
# μέχρι την ερώτηση στο τέλος. Η αναφορά (grafika-<υπολογιστής>-<ημερομηνία>.txt/.json) γράφεται
# στον φάκελο του repo. Στο σχολικό PC χρησιμοποιήστε το φορητό zip (run-grafika.bat).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\school_graphics_test.ps1 [-File bear.webm]
param(
    [string]$File = ''
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $root
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
try {
    if (Test-Path (Join-Path $root '.venv\Scripts\python.exe')) {
        $python = Join-Path $root '.venv\Scripts\python.exe'
    } else {
        $python = 'python'
    }
    & $python -c "import numpy, miniaudio, PySide6, av"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e .[gui]'
        exit 1
    }
    & $python -m unittest tests.test_school_graphics -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests μετρήσεων γραφικών'
        exit 1
    }
    $arguments = @('tools\school_graphics_test.py', '--report-dir', $root)
    if ($File) { $arguments += @('--file', $File) }
    & $python @arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
