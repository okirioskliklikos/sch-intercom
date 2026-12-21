# Μέτρηση player για σενάρια MP3/MP4 (PR 147): PyAV και encoders αντιγράφου, PASS/FAIL ανά βήμα, ~7 λεπτά.
# Παίζει το ίδιο MP4 1080p και αντίγραφα στο μέγεθος της οθόνης (h264_mf, VP8, VP9, libx264) σε μεγιστοποιημένο παράθυρο και ακούγονται σύντομα
# «μπιπ». Μην πατάτε τίποτα. Οι τρόποι Qt (-Modes all) θέλουν: .venv\Scripts\python -m pip install PySide6-Addons
# (ίδια έκδοση με το PySide6 που υπάρχει). Η αναφορά (player-<υπολογιστής>-<ημερομηνία>.txt/.json)
# γράφεται στον φάκελο test-results του repo. Στο σχολικό PC: φορητό zip (run-player.bat).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\player_bench.ps1 [-File video.mp4] [-Modes all]
param(
    [string]$File = '',
    [string]$Modes = 'pyav'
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
    & $python -c "import numpy, sounddevice, av, PySide6"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e .[gui]'
        exit 1
    }
    & $python -m unittest tests.test_player_bench -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests μέτρησης player'
        exit 1
    }
    $arguments = @('tools\player_bench.py', '--modes', $Modes)
    if ($File) { $arguments += @('--file', $File) }
    & $python @arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
