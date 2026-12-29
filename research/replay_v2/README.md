# Simulatore intraday V2

Questo ramo contiene una prova storica separata dal programma operativo. Il nuovo motore gira da terminale, senza avviare TWS, server, scheduler o database. La schermata Simulazione e le API esistenti continuano a usare la versione precedente. I due percorsi restano separati per consentire il confronto. Non usare il vecchio risultato come verifica di questa versione.

## Inizia senza account

Con Python 3.11 o successivo, dalla radice del progetto su Windows, apri PowerShell e avvia

```powershell
powershell -File .\research\replay_v2\prova.ps1
```

Il comando crea un ambiente Python dedicato e una nuova cartella in `$HOME\IntradayStorico`. Recupera campioni pubblici di terze parti su SPY e Apple, controlla calendari, coerenza dei prezzi e duplicati, confronta cinque regole su SPY e verifica la scelta su due periodi successivi separati. Se una fonte cambia il file scaricabile, lo script arresta quella procedura per impedire un confronto silenzioso con dati diversi. I dati precedentemente acquisiti restano disponibili. Vedi [istruzioni manuali e provenienza](FONTI.md) e [periodi recenti](SPY_RECENTE.md).

La prova con i dati consolidati Alpaca SIP è separata e richiede un account autorizzato. [Come preparare lo storico SIP](ALPACA.md). Non pubblicare credenziali, archivi o risultati legati al conto.

## Leggere il risultato

La prima mezz'ora di mercato è il solo dato per costruire il segnale. Il primo acquisto possibile avviene alle 10:01 di New York. Ogni giorno si considera al massimo una posizione long. Le regole, le commissioni ipotizzate e la divisione temporale sono nel [protocollo](PROTOCOLLO.md).

| Regola | Decisione |
| --- | --- |
| cash | Conservare il denaro, senza interessi |
| daily | Tentare un acquisto ogni seduta |
| positive | Acquistare se la prima mezz'ora è positiva |
| negative | Acquistare se la prima mezz'ora è negativa |
| breakout | Aspettare il superamento del massimo iniziale con un tetto al prezzo |
| retest | Attendere un ritorno a metà fra minimo e chiusura iniziali |

Apri `risultati_SPY/summary.json`. La voce `winner` indica la regola scelta sul secondo periodo per il maggiore profitto netto, includendo la possibilità di non fare operazioni. `active_comparator` identifica la migliore delle sole regole attive. L'ultimo periodo è riservato alla verifica. I costi base e maggiorati sono indicati come `base` e `stress`. Ogni finestra di verifica riparte dallo stesso saldo ipotetico. Non sommare i risultati come se provenissero da un solo conto.

- `trades` conta gli acquisti completati, `fees_usd` le commissioni ipotizzate e `net_usd` il profitto o la perdita in dollari. `gross_before_fees_usd` include già la penalità sui prezzi.
- `daily_ci95` è un intervallo esplorativo della media giornaliera in dollari ricampionato su blocchi circolari di cinque sedute con seme 42. Non corregge gli effetti di aver provato più regole.
- `max_dd_pct` misura il massimo calo dal picco sui saldi agli eseguiti e alle chiusure dei minuti. Le oscillazioni all'interno dei minuti possono essere maggiori.
- `excluded` riporta le sedute con minuti mancanti dall'apertura alle 11:15 comprese. Escludere la stessa finestra per tutti migliora la confrontabilità, ma può omettere sedute turbolente. Una data mancante per intero a inizio o fine CSV viene rilevata solo specificando i confini attesi.
- `selection.json` salva la scelta prima della verifica finale. `fills.csv` registra movimenti simulati, quantità, prezzo, commissioni e ambiguità. Il timestamp è l'inizio del minuto in UTC. La sequenza di righe di uno stesso minuto è modellata.

Per ripetere su un file già disponibile, anche quello generato da Alpaca, serve un CSV a un minuto con intestazione `timestamp,symbol,open,high,low,close,volume` e inizio minuto in UTC esplicito. Utilizzare directory di destinazione nuove.

```bash
python -m pip install pandas numpy pandas-market-calendars requests
python -m research.replay_v2.compare --csv ../dati/SPY.csv --symbol SPY --start 2008-01-22 --end 2021-05-06 --out ../prima
python -m research.replay_v2.spy_recente --out ../recenti --reference research/datasets/spy_1d.csv
python -m research.replay_v2.external --selection ../prima/selection.json --csv ../recenti/SPY2223.csv --out ../seconda
python -m research.replay_v2.external --selection ../prima/selection.json --csv ../recenti/SPY2426.csv --out ../terza
```

## Due livelli di precisione

1. [Motore su barre](engine.py). La quantità è limitata dal rischio pianificato e dalla cassa effettivamente disponibile, con riserva per le commissioni. La funzione `from_trade_plan` riceve un piano long del backend e richiede l'istante reale della conferma. Per breakout e close serve un tetto di acquisto esplicito. Sono ammessi solo piani già confermati. L'ora disegnata su un pivot può precedere la conferma di diverse barre.
2. [Motore sulle quotazioni](QUOTES.md). Usa le proposte di acquisto e di vendita, le quantità disponibili, una latenza e le esecuzioni parziali. È una prova separata su un singolo ordine. I due modelli hanno diverse ipotesi e non vanno sommati.

Sul minuto un minimo sotto il limite è un'approssimazione di un acquisto completo. Il superamento della soglia di rottura non garantisce il prezzo modellato. Se la soglia è già superata all'apertura il motore su barre considera il possibile salto, mentre il test sulle quotazioni richiede un nuovo attraversamento osservato. Un ordine immediato già invalidato è scartato. Un limite passivo già presente può subire un salto sotto lo stop. Nel minuto di acquisto intrabarra non si riutilizza il massimo come obiettivo, si considerano solo i livelli superati anche dal prezzo di chiusura stimato, dando priorità allo stop in caso di dubbio. Un semplice tocco non basta per gli obiettivi. Una barra mancante con posizione aperta restituisce un saldo non determinato.

Restano da modellare portafoglio simultaneo, vendite allo scoperto, costi effettivi del conto, valute, profondità e priorità di coda, sospensioni e regole del contratto. Nessuna previsione di profitto.

## Controlli ripetibili

```bash
python -m unittest discover -s research/replay_v2 -t research -v
```

Per riprovare l'anomalia del vecchio motore servono anche le dipendenze del backend e i sei campioni di [FirstRate Data](https://firstratedata.com/free-intraday-data) dell'11–24 dicembre 2026. Per le quotazioni serve PyArrow. Il download controlla le impronte delle copie d'origine. Le fonti possono ruotare i campioni. Se conservi già i due CSV dell'audit con i minuti in seduta e i cinque minuti corrispondenti, puoi passare la loro cartella direttamente a `regression`.

```bash
python -m pip install -r backend/requirements.txt
python -m research.replay_v2.samples --out ../campioni
python -m research.replay_v2.regression --csv ../campioni
python -m pip install pyarrow
python -m research.replay_v2.samples --quotes --out ../campioni
python -m research.replay_v2.prova_quote --data ../campioni
```

La regressione esamina i 199 casi identificati su 4.404 finestre sperimentali. In tutti quei casi anche il primo minuto teoricamente acquistabile è successivo al primo minuto della finestra. La V2 attende un minuto e non deve attribuire un target osservato soltanto prima dell'acquisto. Le posizioni prive di quotazione di uscita restano esplicitamente aperte. Questa è una prova di sequenza e non una statistica di rendimento.

## Verifiche su archivi locali

La [guida ai confronti](CONFRONTO.md) spiega come separare prove per titolo, costo del minuto di attesa ed effetto della conferma. Include il controllo a parità di orario fra due fonti storiche di SPY.
