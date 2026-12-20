# 4.4 βήμα 2: φτιάχνει το dist\sch-intercom-client.zip (φορητός βοηθός δοκιμής για Clients).
# Με -Graphics: dist\sch-intercom-grafika.zip (μετρήσεις γραφικών στο σχολικό PC, βήμα 6,
# docs/scenarios.md §3.7)· -Sample bear.webm: επιπλέον πραγματικό αρχείο στα δείγματα.
# Με -Player: dist\sch-intercom-player.zip (μέτρηση player σεναρίων MP3/MP4, run-player.bat).
# Τρέχει στον υπολογιστή με τον κώδικα και internet:
#   powershell -ExecutionPolicy Bypass -File tools\make_portable.ps1 [-Graphics|-Player] [-Sample X.webm]
# Βλ. tools/make_portable.py και docs/phase4-4.md §6.
param(
    [string]$PythonVersion = '',
    [string]$EmbedZip = '',
    [switch]$Graphics,
    [switch]$Player,
    [string[]]$Sample = @()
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
    $arguments = @('tools\make_portable.py')
    if ($PythonVersion) { $arguments += @('--python-version', $PythonVersion) }
    if ($EmbedZip) { $arguments += @('--embed-zip', $EmbedZip) }
    if ($Graphics) { $arguments += '--graphics' }
    if ($Player) { $arguments += '--player' }
    foreach ($item in $Sample) { $arguments += @('--sample', $item) }
    & $python @arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
