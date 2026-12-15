# Κοινές περιορισμένες ενέργειες εγκατάστασης Manager/Client. Χωρίς μυστικά/αυθαίρετες εντολές.
param(
 [ValidateSet('Query','Private','ManagerInstall','ManagerRemove')][string]$Action = 'Query',
 [string]$ProgramRoot = '',
 [switch]$PublicExitCode,
 [switch]$SkipPrivate,
 [switch]$TestRules
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$prefix = if ($TestRules) { 'School Intercom Test Director ' } else { 'School Intercom Director ' }
$specs = @(@('TCP',50555), @('UDP',50556), @('TCP',50559), @('TCP',50560))
try {
 if ($Action -eq 'Query') {
  $profiles = @(Get-NetConnectionProfile | Select-Object Name,InterfaceIndex,NetworkCategory)
  $public = (@($profiles | Where-Object { $_.NetworkCategory -eq 'Public' }).Count -gt 0)
  if ($PublicExitCode) { if ($public) { exit 2 } else { exit 0 } }
  @{ public = $public; profiles = $profiles } | ConvertTo-Json -Compress -Depth 4
  exit 0
 }
 $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
 $principal = New-Object Security.Principal.WindowsPrincipal($identity)
 if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Απαιτούνται δικαιώματα διαχειριστή.' }
 $failed = $false
 if ($Action -eq 'ManagerRemove') {
  foreach ($spec in $specs) {
   $name = $prefix + $spec[0] + ' ' + $spec[1]
   Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  }
  exit 0
 }
 if ($Action -eq 'ManagerInstall') {
  foreach ($spec in $specs) {
   $name = $prefix + $spec[0] + ' ' + $spec[1]
   # Μόνο οι δικοί μας σταθεροί κανόνες. Δεν διαγράφονται Block ή κανόνες πολιτικής.
   Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
   New-NetFirewallRule -Name $name -DisplayName $name -Direction Inbound -Action Allow -Protocol $spec[0] -LocalPort $spec[1] -Profile Private,Domain -RemoteAddress LocalSubnet | Out-Null
  }
 }
 if (-not $SkipPrivate) {
  foreach ($network in @(Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' })) {
   try { Set-NetConnectionProfile -InterfaceIndex $network.InterfaceIndex -NetworkCategory Private }
   catch { $failed = $true; Write-Warning 'Το δίκτυο δεν ορίστηκε ως ιδιωτικό.' }
  }
 }
 if ($Action -eq 'ManagerInstall') {
  if (-not $ProgramRoot) { $ProgramRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent }
  $pythonPaths = @((Join-Path $programRoot 'python\python.exe'), (Join-Path $programRoot 'python\pythonw.exe'))
  # CIM επιστρέφει και αριθμητικές enum τιμές, όχι πάντα ονόματα.
  # Φιλτράρουμε μετά την ανάγνωση ώστε η απουσία Block να μην είναι query error.
  $blocks = @(Get-NetFirewallRule -PolicyStore ActiveStore -ErrorAction Stop | Where-Object {
   ([int]$_.Enabled -eq 1) -and ([int]$_.Direction -eq 1) -and ([int]$_.Action -eq 4) -and
   (([int]$_.Profile -eq 0) -or (([int]$_.Profile -band 3) -ne 0)) -and
   (([string]($_ | Get-NetFirewallApplicationFilter).Program -eq 'Any') -or
    ($pythonPaths -contains [string]($_ | Get-NetFirewallApplicationFilter).Program))
  })
  foreach ($rule in $blocks) {
   $ports = @($rule | Get-NetFirewallPortFilter)
   foreach ($port in $ports) {
    if ([string]$port.LocalPort -eq 'Any' -or ([string]$port.LocalPort -match '50555|50556|50559|50560')) {
     Write-Warning 'Υπάρχει κανόνας αποκλεισμού που μπορεί να εμποδίζει τον Manager.'
     exit 3
    }
   }
  }
 }
 if ($failed) { exit 2 }
 exit 0
} catch { Write-Error $_; exit 1 }
