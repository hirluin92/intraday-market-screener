# Laboratorio intraday su più strumenti

Ricerca storica autonoma, ciclo 1 del 29 dicembre 2026. Non importa il backend, non richiede chiavi, non apre connessioni e non inoltra ordini. La logica di ricerca rimane separata da quella del servizio. I file con prezzi, eventi e risultati restano fuori da Git.

## Perimetro

- `Piano.md` descrive i due esperimenti primari, i periodi e la graduatoria. `Protocollo_calcolo.md` documenta le scelte numeriche, incluse le parità e le prove con segni mensili casuali.
- `catalogo.md`, `relative.md` e `giornaliere.md` descrivono le 76 regole principali. Le prime 50 operano su barre a mezz'ora, le altre 26 usano lo storico disponibile alla chiusura precedente. Ogni posizione si chiude entro la seduta. `gruppi.json` fissa i 94 strumenti sovrapposti, 22 dei quali osservati a mezz'ora. Le sigle SPY, QQQ, IWM e DIA indicano ETF, non livelli ufficiali di indici.
- `satelliti.md` specifica due famiglie di prove supplementari. `ricerca.md` confronta le ipotesi con le fonti pubbliche e segnala le differenze dai lavori citati.
- `approfondimenti.py` aggiunge, dopo i primi risultati, un controllo su un solo acquisto al giorno per le quattro varianti di rottura iniziale. Si prende il primo ingresso misurabile e in caso di parità il primo simbolo in ordine alfabetico. Il programma riepiloga anche le categorie e verifica il conto giornaliero a prezzi grezzi. Anche `sensibilita.py` è successivo alla lettura dei risultati. Confronta la regola di divergenza tra notte e giorno sugli stessi segnali dei sei strumenti con barre al minuto, entrando un minuto dopo l’apertura e uscendo all’inizio dell’ultimo minuto. Questi controlli descrittivi non contribuiscono alla selezione primaria.

## Esecuzione locale

Usare Python 3.12, NumPy 2.3.5 e pandas 2.2.3. Dalla cartella di questo modulo, avviare i test con `python -m unittest -v`. Per ricalcolare i risultati impostare D sul percorso della cartella dati privata estratta, esterna al checkout. Lo script del motore genera nuovamente gli esiti, quindi usare una copia di lavoro. Esempio Bash con l'archivio al minuto accanto alla cartella dati.

```bash
export OPENBLAS_NUM_THREADS=1
python motore.py --root "$D" --output "$D/esiti"
python audit.py --root "$D"
python verifica_prezzi.py --root "$D"
python satelliti.py --zip "$D/../Alpaca-SIP-2020-2026.zip" --chunks "$D/chunks" --calendario "$D/calendario.csv" --output "$D/esiti/satelliti"
python approfondimenti.py --root "$D" --output "$D/esiti"
python sensibilita.py --root "$D" --output "$D/esiti" --zip "$D/../Alpaca-SIP-2020-2026.zip"
```

Per esaminare i risultati salvati si può partire da `python audit.py --root "$D"` senza rilanciare il motore. Il flag `--solo-esiti` salta il confronto dei prezzi con le barre. Per rigenerare anche le barre alternative da un minuto usare `python prepara.py --root "$D" --archivio "$D/../Alpaca-SIP-2020-2026.zip"` prima di `verifica_prezzi.py`. Solo il ricalcolo dai minuti, il controllo degli orari e le prove satelliti richiedono l'archivio separato.

## Dati d'ingresso privati

- La cartella D contiene una copia di `gruppi.json`, `sedute.csv` (colonna date, 2016–2026) e `calendario.csv` (date, market_open, market_close in UTC, 2020–2026). Calendari NYSE da pandas_market_calendars 5.7.3 fino al 28 dicembre 2026 incluso.
- `ref/SIMBOLO_split.csv` e `ref/SIMBOLO_raw.csv` sono barre giornaliere di Alpaca, feed SIP. Campi date, open, high, low, close, volume. La rettifica split comprende frazionamenti e raggruppamenti. Non si presume che la classificazione corrente dei titoli fosse nota in passato.
- `chunks/SIMBOLO_ANNO.csv` contiene le barre SIP native a 30 minuti con rettifica split, limitate al calendario di seduta. Campi senza intestazione con inizio intervallo UTC e i cinque valori OHLCV. I corrispondenti .ok documentano simbolo, anno, pagina, estremi richiesti, righe ottenute, estremi restituiti, righe tenute e indicatore di prosecuzione. I timestamp sono le chiavi del controllo di completezza.
- `dati/SIMBOLO.csv` contiene le ricostruzioni alternative a 30 minuti sui sei strumenti. L'archivio separato di partenza usa barre grezze SIP di un minuto nelle cartelle clean e dicembre-riservato, con un CSV per simbolo.
- Le date sono allineate sul calendario senza interpolazione. I prezzi di riferimento possono differire dai prezzi negoziabili. Mancano quotazioni bid e ask, ordini ineseguiti, impatto effettivo, cambi, tasse e condizioni specifiche del broker. Le operazioni diagnostiche ribassiste ignorano prestito e disponibilità. Il periodo 2025–26 è un confronto storico, non una conferma prospettica.

## Come leggere i risultati in esiti

1. `conti.csv` riassume i due conti separati. Le righe di `conto_*.csv` sono le posizioni scelte in ordine cronologico, le serie `mesi_*.csv` sono i risultati mensili. Gli importi sono in USD su 1.000 USD per posizione e non sono percentuali sul capitale personale.
2. `selezione.csv` riporta la graduatoria applicata ai conti. `tutte.csv` contiene anche le ipotesi escluse. Le fasi svil, ver e fin indicano sviluppo, verifica intermedia e confronto finale. Il campo idonea riguarda esclusivamente le fasi precedenti al 2025. Posizione zero indica esclusione dai dieci posti. Filtri_finali verifica i criteri economici sull'intero biennio finale. Supera_tutto richiede anche idoneità iniziale e controllo statistico congiunto. Un netto individuale positivo non basta.
3. `per_*.csv` contiene i conteggi. `categorie.csv` e `categorie_regola.csv` descrivono le prove con almeno 50 eseguiti finali. Le mediane fra combinazioni non sono profitti di conto. `sistematico_*.csv` riporta i riferimenti di acquisto giornaliero. `short_*.csv` è diagnostica separata.
4. `eventi_*.npz` contiene gli indici a base zero di combinazione e seduta, direzione, barra di ingresso, prezzi e anagrafiche separate. Aprire con `numpy.load(path, allow_pickle=False)`. Le righe delle matrici mensili sono in `netti_mensili.csv`, i massimi ricampionati in `massimi.npy`. `audit.py` ricontrolla i prezzi degli eventi, le graduatorie, i conti e le statistiche con un calcolo separato. Per due indicatori ricostruisce anche i segnali da zero, orb30 e g_inversione3.
5. Le serie `copertura_*`, `buchi_*`, `riscontro_*` descrivono i dati e i controlli, `satelliti/` conserva gli esperimenti secondari. I file `orb_primo_segnale.csv` e `orb_conto.csv` documentano l'analisi aggiuntiva con una posizione al giorno. I conteggi per anno sono inclusi nei totali di periodo.
