# Μέτρηση player για σενάρια MP3/MP4 (PR 147): QtMultimedia ή PyAV, PASS/FAIL ανά βήμα, ~5 λεπτά.
# Παίζει το ίδιο MP4 1080p (και αντίγραφο στο μέγεθος της οθόνης) με όλους τους τρόπους σε μεγιστοποιημένο παράθυρο και ακούγονται σύντομα
# «μπιπ». Μην πατάτε τίποτα. Χρειάζεται μία φορά: .venv\Scripts\python -m pip install PySide6-Addons
# (ίδια έκδοση με το PySide6 που υπάρχει). Η αναφορά (player-<υπολογιστής>-<ημερομηνία>.txt/.json)
# γράφεται στον φάκελο test-results του repo. Στο σχολικό PC: φορητό zip (run-player.bat).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\player_bench.ps1 [-File video.mp4]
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
    & $python -c "import numpy, sounddevice, av, PySide6.QtMultimedia"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e .[gui] PySide6-Addons'
        exit 1
    }
    & $python -m unittest tests.test_player_bench -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests μέτρησης player'
        exit 1
    }
    $arguments = @('tools\player_bench.py')
    if ($File) { $arguments += @('--file', $File) }
    & $python @arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
