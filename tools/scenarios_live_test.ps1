# Σενάρια: αυτόματη πραγματική δοκιμή Windows, 14 βήματα PASS/FAIL (13 με -NoEar).
# Πρώτα όλα τα unit tests των σεναρίων (μοντέλο, διανομή, εκτέλεση, παράθυρο Client, σελίδα
# «Σενάρια», Προεπισκόπηση, προγραμματισμός, Κεντρική/γρήγορα κουμπιά), μετά ένας προσωρινός
# Manager και δύο Clients σε loopback 127.0.0.1: διανομή, συγχρονισμένη εκτέλεση, παράθυρο
# σεναρίου στην πραγματική οθόνη, ✋ «Συνέχεια», ανακοίνωση με παύση/χαμήλωμα, Client που
# μπαίνει στη μέση, διακοπή, προγραμματισμένο σενάριο (έως ~80 s αναμονή), Καταγραφές, .sics.
# Το τελευταίο βήμα παίζει σενάριο στα ηχεία και ρωτά αν ακούστηκε (-NoEar: παράλειψη).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\scenarios_live_test.ps1 [-NoEar]
param([switch]$NoEar)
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
    & $python -c "import miniaudio, PIL, PySide6"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: λείπουν πακέτα. Τρέξτε: .venv\Scripts\python -m pip install -e ".[gui]"'
        exit 1
    }
    & $python -m unittest tests.test_scenarios_model tests.test_scenario_media tests.test_scenario_run tests.test_scenario_window tests.test_scenarios_page tests.test_scenario_viewer tests.test_scenario_scheduler tests.test_scenario_home tests.test_director_qt_gui tests.test_ui_theme -v
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'FAIL: unit tests σεναρίων'
        exit 1
    }
    $extra = @()
    if ($NoEar) { $extra += '--no-ear' }
    & $python tools\scenarios_live_test.py @extra
    $status = $LASTEXITCODE
    exit $status
} finally {
    Pop-Location
}
