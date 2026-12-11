param([string]$Out = (Join-Path $env:TEMP 'school-intercom-installer-ui'), [string]$Iscc = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
$previous = $env:SCH_CAPTURE_INSTALLER
try {
 $env:SCH_CAPTURE_INSTALLER = $Out
 if ($Iscc) { & $python (Join-Path $PSScriptRoot 'compile_installers.py') $Iscc }
 else { & $python (Join-Path $PSScriptRoot 'compile_installers.py') }
 $code = $LASTEXITCODE
 if ($code -eq 0) { Write-Output "PASS: μεταγλώττιση και έλεγχοι UI. Στιγμιότυπα: $Out" }
 else { Write-Output 'FAIL: μεταγλώττιση ή έλεγχος UI' }
} finally { $env:SCH_CAPTURE_INSTALLER = $previous }
exit $code
