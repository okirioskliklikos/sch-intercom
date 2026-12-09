# Διάγνωση: «Φάσμα» (OpenGL) μαύρο μέσα στο παράθυρο σεναρίου. Ανοίγει πραγματικά παράθυρα
# στην οθόνη και φωτογραφίζει την περιοχή του «Φάσματος» σε 5 συνδυασμούς (μόνο του, μέσα στο
# σενάριο με/χωρίς fade, νέο/μεταφερμένο). PASS = δεν είναι μαύρο. Μην πατάτε τίποτα (~20 s).
# Εκτέλεση: powershell -ExecutionPolicy Bypass -File tools\spectrum_embed_live_test.ps1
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
    & $python tools\spectrum_embed_live_test.py
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
