# setup.exe του Client με έλεγχο του πακέτου: 8 βήματα PASS/FAIL και σύνολο.
# Ελέγχει με την Python του πακέτου ότι φορτώνουν miniaudio, numpy, sounddevice, PySide6 με
# OpenGL, pycaw, winrt και όλα τα modules του Client· μόνο τότε φτιάχνει το setup.exe.
# Χρειάζεται internet και Inno Setup 7 ή 6. Βλ. tools/client_build_check.py.
#   powershell -ExecutionPolicy Bypass -File tools\client_build_check.ps1 [-Version 1.0.0] [-ManagerCert <manager-ca.pem>] [-Sign <κλειδί.pem>]
param(
    [string]$Version = '',
    [string]$PythonVersion = '',
    [string]$EmbedZip = '',
    [switch]$NoSetup,
    [string]$Sign = '',
    [string]$ManagerCert = ''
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
    $arguments = @('tools\client_build_check.py')
    if ($Version) { $arguments += @('--version', $Version) }
    if ($PythonVersion) { $arguments += @('--python-version', $PythonVersion) }
    if ($EmbedZip) { $arguments += @('--embed-zip', $EmbedZip) }
    if ($NoSetup) { $arguments += '--no-setup' }
    if ($Sign) { $arguments += @('--sign', $Sign) }
    if ($ManagerCert) { $arguments += @('--manager-cert', $ManagerCert) }
    & $python @arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
