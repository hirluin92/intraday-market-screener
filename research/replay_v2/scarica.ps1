# Avvio da PowerShell con Python 3.11 o successivo. Solo dati, nessun invio di ordini.
param(
    [string]$Inizio = '2020-01-01',
    [string]$Fine = (Get-Date -Day 1).AddDays(-1).ToString('yyyy-MM-dd'),
    [string]$Titoli = 'AAPL,AMD,AMZN,NVDA,TSLA,SPY',
    [string]$Nome = ''
)
$ErrorActionPreference = 'Stop'
if ($Inizio -notmatch '^\d{4}-\d{2}-\d{2}$' -or $Fine -notmatch '^\d{4}-\d{2}-\d{2}$') {
    throw 'Usare date nel formato YYYY-MM-DD.'
}
if (-not $Nome) { $Nome = "USA_${Inizio}_${Fine}" }
if ($Nome -notmatch '^[A-Za-z0-9][A-Za-z0-9_-]*$') {
    throw 'Per Nome usare solo lettere, cifre, trattini e trattini bassi.'
}
$baseDir = Join-Path $HOME 'IntradayStorico'
$cartella = Join-Path $baseDir $Nome
$venv = Join-Path $baseDir 'ambiente'
$interprete = Join-Path $venv 'Scripts\python.exe'
if (Test-Path -LiteralPath $cartella) {
    throw "La cartella $cartella esiste gia. Scegli un altro -Nome per creare una nuova copia."
}
if (-not (Test-Path -LiteralPath $interprete)) {
    if (Get-Command py -CommandType Application -ErrorAction SilentlyContinue) {
        & py -3 -m venv $venv
    } else {
        & python -m venv $venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Creazione ambiente fallita. Controlla Python 3.11 o successivo.' }
}
& $interprete -c "import sys; sys.exit(int(sys.version_info < (3, 11)))"
if ($LASTEXITCODE -ne 0) { throw "Richiesto Python 3.11 o successivo nell'ambiente $venv." }
& $interprete -m pip install --disable-pip-version-check '--only-binary=:all:' 'pandas>=2.0' 'pandas-market-calendars>=4.3' 'requests>=2.31'
if ($LASTEXITCODE -ne 0) { throw 'Installazione pacchetti fallita.' }
Push-Location (Join-Path $PSScriptRoot '..\..')
try {
    & $interprete -B -m unittest -q research.replay_v2.test_sip
    if ($LASTEXITCODE -ne 0) { throw 'Controlli preliminari falliti.' }
    & $interprete -B -m research.replay_v2.sip --symbols $Titoli --start $Inizio --end $Fine --out $cartella --prompt --allow-gaps
    if ($LASTEXITCODE -ne 0) { throw 'Download interrotto. Risolvi il problema indicato e ripeti lo stesso comando.' }
    $report = Get-Content -LiteralPath (Join-Path $cartella 'manifest.json') -Raw | ConvertFrom-Json
    if ($report.status -eq 'gaps') {
        Write-Warning 'Archivio con lacune. Controlla lacune.csv e qualita.csv prima dei test.'
    }
    Write-Output "Dati salvati in $cartella"
} finally {
    Pop-Location
}
