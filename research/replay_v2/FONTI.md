# Riprodurre il test senza account Alpaca

Dalla radice del progetto, su Windows con Python 3.11 o successivo, esegui in PowerShell il comando seguente.

```powershell
powershell -File .\research\replay_v2\prova.ps1
```

Il programma crea o riutilizza un ambiente dedicato sotto `$HOME\IntradayStorico`, installa i tre pacchetti Python necessari e apre una nuova cartella datata per ogni prova. Scarica i dati pubblici di SPY e AAPL, li confronta con altre due pubblicazioni giornaliere e simula le operazioni solo su SPY. Non invia ordini e non richiede chiavi del broker.

Controlla `risultati_SPY/summary.json` per i risultati, `risultati_SPY/selection.json` per la scelta prima della verifica finale e `risultati_SPY/fills.csv` per gli eseguiti simulati. Se vince `cash`, il confronto ha preferito lasciare il denaro fermo. Il risultato su un campione storico non garantisce guadagni futuri.

## Fonti e cautele

- [SPY al minuto](https://www.kaggle.com/datasets/gratefuldata/intraday-stock-data-1-min-sp-500-200821) dal 22 gennaio 2008 al 6 maggio 2021 e [riferimento giornaliero](https://www.kaggle.com/datasets/guillemservera/sp500-nasdaq-spy-qqq-ohlcv-data). Per allineare la seduta aggiungiamo due ore all'orario del file, poi interpretiamo il valore come ora di New York. È un'ipotesi ricavata dagli estremi della seduta. Trattamento dei dividendi e unità dei volumi non certificati.
- [AAPL al minuto](https://www.kaggle.com/datasets/johnkd/aapl-historical-intraday-dataset) dal 4 gennaio 2010 al 31 dicembre 2019 e [riferimento giornaliero](https://www.kaggle.com/datasets/shiivvvaam/apple-stock-market-historical-data-1980-2024). Assumiamo ora di New York. I prezzi sono dichiarati rettificati per dividendi e frazionamenti. Evitiamo di dimensionare acquisti storici in dollari su questi prezzi.

Sono archivi pubblicati da terzi. I dataset giornalieri servono come controllo e potrebbero condividere fonti originarie con quelli al minuto. Le aste e le diverse convenzioni di chiusura possono produrre scostamenti. Consultare le condizioni di ogni pubblicazione. Le copie grezze restano sul PC.

Il programma controlla l'impronta SHA-256 di ogni archivio prima di leggerlo. Se Kaggle restituisce un'altra versione o richiede un accesso, la procedura si ferma. Verifica la fonte prima di cambiare l'impronta. I file al minuto conservano solo i prezzi coerenti con volumi positivi nella seduta NYSE. Rimuoviamo duplicati identici e blocchiamo quelli discordanti. Nessuna interpolazione dei minuti mancanti.

- `*-quality.json` e `*-sessions.csv` documentano copertura, scarti e impronte.
- `daily-check.json` confronta il movimento dall'apertura alla chiusura sulle sedute complete. Per SPY misura anche le differenze dei prezzi in dollari.
- `extremes.json` e `*-extremes.csv` identificano massimi o minimi intraday oltre il range giornaliero della fonte di confronto di più dello 0,50%. Per AAPL i prezzi sono normalizzati rispetto alle rispettive aperture. Le anomalie vengono segnalate senza modificare i prezzi.

## Esecuzione diretta con Python

Dalla radice del progetto, scegli una cartella nuova esterna al checkout. Per usare copie già scaricate, inserisci nella cartella solo gli archivi originali `SPY.zip`, `AAPL.zip`, `SPY-daily.zip` e `AAPL-daily.zip`.

```bash
python -m pip install pandas pandas-market-calendars requests
python -m research.replay_v2.storico_pubblico --symbol SPY --out ../prova
python -m research.replay_v2.storico_pubblico --symbol AAPL --out ../prova
python -m research.replay_v2.verifica_diaria --out ../prova
python -m research.replay_v2.verifica_estremi --out ../prova
python -m research.replay_v2.compare --symbol SPY --csv ../prova/SPY.csv --out ../prova/risultati_SPY
```
