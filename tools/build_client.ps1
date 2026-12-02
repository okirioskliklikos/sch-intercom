# Ένα αρχείο Client για εγκατάσταση και ενημέρωση (tools/build_client.py).
# Τρέχει μέσω του build-release.cmd στη ρίζα του repository:
#   build-release <κλειδί.pem> [έκδοση]   (στο PowerShell: .\build-release <κλειδί.pem> [έκδοση])
# Χρειάζεται internet και Inno Setup 7 ή 6.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$arguments = @($args)
Push-Location $root
try {
    if (Test-Path (Join-Path $root '.venv\Scripts\python.exe')) {
        $python = Join-Path $root '.venv\Scripts\python.exe'
    } else {
        $python = 'python'
    }
    & $python tools\build_client.py @arguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
