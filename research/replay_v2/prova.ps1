# Prova locale senza credenziali e senza connessione al broker.
$ErrorActionPreference = 'Stop'
$baseDir = Join-Path $HOME 'IntradayStorico'
$cartella = Join-Path $baseDir ('Prova_' + (Get-Date -Format 'yyyyMMdd_HHmmss_fff'))
$venv = Join-Path $baseDir 'ambiente'
$interprete = Join-Path $venv 'Scripts\python.exe'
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

    Write-Output "Cartella della prova $cartella"
    foreach ($simbolo in @('SPY','AAPL')) {
        & $interprete -B -m research.replay_v2.storico_pubblico --symbol $simbolo --out $cartella
        if ($LASTEXITCODE -ne 0) { throw "Errore nel recupero dei prezzi di $simbolo. Controlla il messaggio precedente." }
    }
    foreach ($modulo in @('verifica_diaria','verifica_estremi')) {
        & $interprete -B -m "research.replay_v2.$modulo" --out $cartella
        if ($LASTEXITCODE -ne 0) { throw "Verifica delle fonti interrotta. Controlla il messaggio precedente." }
    }
    $prezzi = Join-Path $cartella 'SPY.csv'
    $risultati = Join-Path $cartella 'risultati_SPY'
    & $interprete -B -m research.replay_v2.compare --symbol SPY --csv $prezzi --out $risultati
    if ($LASTEXITCODE -ne 0) { throw 'Confronto interrotto.' }
    $res = Get-Content -LiteralPath (Join-Path $risultati 'summary.json') -Raw | ConvertFrom-Json
    $vincitore = $res.winner
    $netto = $res.final.base.$vincitore.net_usd
    Write-Output "Regola scelta nella fase di selezione $vincitore"
    if ($vincitore -eq 'cash') { Write-Output 'La regola scelta tiene il denaro fermo.' }
    Write-Output "Risultato netto della regola nel periodo finale $netto USD"
    $scelta = Join-Path $risultati 'selection.json'
    $confronto = $res.active_comparator
    Write-Output "Regola attiva di confronto $confronto"
    & $interprete -B -m research.replay_v2.spy_recente --out $cartella --reference research/datasets/spy_1d.csv
    if ($LASTEXITCODE -ne 0) { throw 'Fonti recenti non disponibili. La prova iniziale resta salvata.' }
    foreach ($periodo in @('SPY2223','SPY2426')) {
        $file = Join-Path $cartella ($periodo + '.csv')
        $verifica = Join-Path $cartella ('risultati_' + $periodo)
        & $interprete -B -m research.replay_v2.external --selection $scelta --csv $file --out $verifica
        if ($LASTEXITCODE -ne 0) { throw "Verifica interrotta per $periodo." }
        $riepilogo = Get-Content -LiteralPath (Join-Path $verifica 'summary.json') -Raw | ConvertFrom-Json
        $utile = $riepilogo.final.base.$confronto.net_usd
        Write-Output "Risultato della regola attiva in $periodo con i costi ipotizzati $utile USD"
    }
    Write-Output "Archivio e risultati della prova in $cartella"
} finally {
    Pop-Location
}
