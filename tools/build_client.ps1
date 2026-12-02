# setup.exe του Client με το πιστοποιητικό του Manager μέσα (tools/build_client.py).
# Τρέχει μέσω του build-client.cmd στη ρίζα του repository:
#   build-client C:\certs\manager-ca.pem 1.0.1        (στο PowerShell: .\build-client ...)
# Χρειάζεται internet και Inno Setup 7 ή 6.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
# Σχετική διαδρομή του pem: από τον φάκελο όπου γράφτηκε η εντολή, πριν από το Push-Location.
$arguments = @($args)
if ($arguments.Count -ge 1 -and (Test-Path -LiteralPath $arguments[0] -PathType Leaf)) {
    $arguments[0] = (Resolve-Path -LiteralPath $arguments[0]).Path
}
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
