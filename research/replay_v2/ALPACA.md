# Scaricare i prezzi storici USA

Il programma fa soltanto richieste di lettura ad Alpaca per ottenere prezzi e quotazioni. Non invia ordini, non accede al saldo e non apre TWS.

## Primo avvio su Windows

1. Nella [dashboard di Alpaca](https://app.alpaca.markets/) scegli il conto di simulazione, chiamato Paper Trading. Procurati la coppia API Key ID e Secret Key dalle API Keys. Sono credenziali riservate. Usale solo sul tuo computer, senza inviarle in chat, inserirle nel codice o incollarle nella riga di comando.
2. Con Python 3.11 o successivo installato, apri PowerShell nella radice del progetto e avvia il comando seguente.
3. Se non hai già impostato le variabili locali `APCA_API_KEY_ID` e `APCA_API_SECRET_KEY`, il programma chiederà le due chiavi. Incollale una alla volta nel campo nascosto e premi Invio. Non appariranno caratteri durante l’inserimento.

```powershell
powershell -File .\research\replay_v2\scarica.ps1
```

Lo script prepara un ambiente Python dedicato sotto `$HOME\IntradayStorico\ambiente`, installa i tre pacchetti necessari, esegue i test offline e poi avvia il download. I dati restano sotto `$HOME\IntradayStorico`, fuori dal progetto. Il periodo standard inizia il 1° gennaio 2020 e termina l'ultimo giorno del mese scorso. I titoli iniziali sono AAPL, AMD, AMZN, NVDA, TSLA e SPY. Questa selezione serve ad avviare i test e non rappresenta l’intero mercato storico.

**Se si interrompe, ripeti lo stesso comando.** I mesi conclusi e verificati restano nella sottocartella `.sip-cache`. Il programma riparte dall'inizio del mese interrotto. Lascia spazio per la cache e la copia finale. File incompleti o modificati bloccano il riuso. In questo caso sposta altrove la sola cartella mensile indicata nel messaggio e riprova. Per aggiornare un archivio già pubblicato, scegli un nuovo `-Nome`. Per acquisire di nuovo mesi già in cache, spostali prima in una cartella separata. Il controllo automatico delle impronte verifica l'integrità della copia locale, senza interrogare il fornitore per eventuali correzioni successive.

Per una verifica breve prima dello scaricamento completo, puoi usare questo comando.

```powershell
powershell -File .\research\replay_v2\scarica.ps1 -Inizio 2024-07-03 -Fine 2024-07-05 -Titoli "AAPL,AMD" -Nome Prova
```

## Leggere il risultato

- `1m.csv` contiene le barre al minuto della seduta regolare USA con prezzi e volumi grezzi. L'orario UTC indica l'inizio della barra. I suoi valori finali si conoscono solo dopo la chiusura e la ricezione del dato.
- `5m.csv` e `15m.csv` contengono solo aggregati con tutti i minuti presenti. Nessun prezzo mancante viene inventato. Il calendario NYSE comprende ora legale e chiusure anticipate.
- `qualita.csv` riassume la copertura di ogni titolo e seduta. `lacune.csv` elenca ciascun minuto assente. Una lacuna può essere causata da assenza di scambi idonei, sospensioni, cambi di simbolo, errori del fornitore o altri motivi.
- `manifest.json` registra fonte, parametri, versioni, mesi usati, tentativi e impronte SHA-256. `complete` indica che la griglia è coperta. `gaps` avverte che ci sono buchi. Prima dei confronti escludere sedute incomplete secondo una regola prefissata e contarle a parte.

L'API viene interrogata per simbolo letterale con `asof=-`, senza unire nomi precedenti, e per i prezzi con `adjustment=raw`. Servono verifiche distinte su split, dividendi, cambi di ticker, sospensioni e società uscite dal mercato prima di confrontare strategie pluriennali. I file sono organizzati per seduta e titolo. Riordina per orario prima di simulare un conto su più titoli. Le barre non contengono la sequenza dei singoli scambi.

## Avvio diretto in Python

Esegui i comandi dalla radice del progetto con un ambiente Python 3.11 o successivo e una destinazione nuova esterna al progetto. Il modulo da solo blocca la pubblicazione finale in presenza di minuti mancanti. Usa `--allow-gaps` per ispezionare un archivio con lacune, come fa il comando Windows.

```bash
python -m pip install pandas pandas-market-calendars requests
python -m unittest -v research.replay_v2.test_sip
python -m research.replay_v2.sip --symbols AAPL,AMD,AMZN,NVDA,TSLA,SPY --start 2020-01-01 --end 2026-11-30 --out ../storico_USA --prompt --allow-gaps
```

## Quotazioni per ricostruire gli ingressi

Una richiesta facoltativa consente di scaricare bid e ask, cioè i prezzi proposti rispettivamente da compratori e venditori. Usa una finestra di massimo 15 minuti all'interno di una seduta, in UTC, con inizio incluso e fine esclusa.

```bash
python -m research.replay_v2.sip --symbols AAPL --start 2024-07-03T13:30:00Z --end 2024-07-03T13:35:00Z --out ../quote_AAPL --quotes --prompt
```

`quotes.csv` mantiene gli orari fino ai nanosecondi e le quantità nelle unità del feed. Controlla tali unità e le condizioni di mercato prima di simulare le quantità. Le righe con prezzi o quantità non positivi oppure bid maggiore o uguale all'ask riportano `valid=0`. Vanno mantenute per segnalare l'interruzione di una quotazione utilizzabile. Gli aggiornamenti distinti sullo stesso titolo e istante conservano l'ordine ricevuto. Le ripetizioni identiche a parità di timestamp sono contate e rimosse. Una quotazione disponibile non garantisce l'esecuzione di un ordine.

## Limiti di accesso

Il programma chiede esplicitamente il feed consolidato SIP e richiede che l'intervallo sia terminato da almeno 15 minuti. L'accesso dipende dai permessi del conto. Un errore 401 richiede di verificare le due chiavi. Per un 403 controlla il diritto di accesso allo storico SIP e l'intervallo richiesto. Non avviene alcun passaggio automatico al singolo mercato IEX. Per errori temporanei e limite di richieste sono previsti fino a cinque tentativi. I test allegati usano risposte simulate, senza credenziali reali.

Documentazione ufficiale di Alpaca su [conto simulato](https://docs.alpaca.markets/us/docs/paper-trading), [autenticazione ai dati](https://docs.alpaca.markets/us/v1.1/docs/about-market-data-api), [copertura e ritardo del feed](https://docs.alpaca.markets/us/docs/market-data-faq), [barre storiche](https://docs.alpaca.markets/us/reference/stockbars) e [quotazioni storiche](https://docs.alpaca.markets/us/reference/stockquotes-1).
