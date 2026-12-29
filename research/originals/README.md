# Verifica offline delle regole originali

Questo laboratorio si appoggia al backend esistente. Non avvia FastAPI, non apre una connessione al broker e non invia ordini. Non modifica il comportamento dell'applicazione. I risultati numerici dipendono dagli input locali. I file grezzi, i registri e gli importi vanno conservati fuori dal repository.

## Ripetere la prova

Da una copia fidata del repository, usare Linux, Python 3.11, g++ con C++17, le dipendenze backend e quelle in requirements-audit.txt. Versioni di riferimento della prova, non vincoli dell'applicazione. Impostare D sullo storico privato decompresso e W su una directory di lavoro separata. Il calendario e i frazionamenti coprono solo le sei serie e le date di questo studio.

* D/clean e D/dicembre-riservato contengono ciascuna un CSV per SPY, AAPL, AMD, AMZN, NVDA e TSLA, per esempio SPY.csv. Il secondo percorso accetta anche il nome reserved. Timestamp UTC di inizio minuto in ordine crescente, con campi timestamp,symbol,open,high,low,close,volume. Solo seduta ordinaria, feed SIP senza aggiustamenti, dal 2 gennaio 2020 al 30 novembre 2026 e dal 1 al 28 dicembre 2026.
* W/inputs contiene un CSV per simbolo con date (YYYY-MM-DD), raw e split, rispettivamente chiusura giornaliera senza rettifiche e rettificata per frazionamenti. Una riga per seduta. È necessario SPY per il filtro del giorno precedente. Le altre serie consentono la verifica dei fattori di rettifica con --daily.
* Avviare dalla radice del checkout, senza configurare credenziali. Il percorso assoluto di W deve essere esterno al checkout. Su dataset di più anni, i calcoli richiedono vari minuti e diversi GB di spazio. Il modulo alternatives_original esegue la parte di calcolo dello script di ricerca indicato in --repo dopo averne escluso il blocco SQL. Usare soltanto la propria copia verificata.

```bash
set -eu
R="$PWD"
S="$R/research/originals"
: "${D:?directory assoluta dati}" "${W:?directory assoluta di lavoro}"
export PYTHONPATH="$R/backend:$R:$S"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$W"
g++ -std=c++17 -O3 -shared -fPIC "$S/fills.cpp" -o "$S/fills.so"
python -m pytest -q "$S"/test_*.py
python "$S/bars_original.py" --data "$D" --daily inputs
python "$S/extract_original.py" --output signals bars/*.csv
python "$S/extract_original.py" --positions --output positions bars/*.csv
python "$S/extract_original.py" --us-session --output signals_us bars/*.csv
python "$S/verify_original.py" bars/*.csv
python "$S/plans_original.py"
python "$S/plans_original.py" --us-session
python "$S/ui_original.py"
python "$S/ui_original.py" --audit-only
python "$S/replay_original.py" --data "$D"
python "$S/replay_original.py" --data "$D" --us
python "$S/portfolios.py"
python "$S/diagnostics_original.py"
python "$S/legacy_original.py" --repo "$R"
python "$S/variants_original.py"
python "$S/variants_intraday.py" --data "$D"
python "$S/alternatives_original.py" --repo "$R" --data "$D"
```

## Leggere i risultati

* bars usa solo intervalli completi. Le ore partono alle 09:30 di New York. La barra finale è accorciata. Il fattore di frazionamento viene invertito prima del calcolo delle azioni. L'aggregazione ricostruita può differire da quella del provider a un'ora. Le serie sono continue, invece lo scheduler può ricaricare una finestra limitata.
* signals richiama i rilevatori del backend. Il modo original guarda l'intera storia ed è volutamente retrospettivo. Il modo causal ritarda i sei segnali di massimo o minimo simmetrico alla chiusura della quinta barra successiva, ricostruisce i livelli disponibili progressivamente e limita le statistiche ai dati osservabili. known_timestamp indica l'inizio dell'ultima barra necessaria. Non si può operare sul suo prezzo di apertura. Dopo le prime 50 barre, verify confronta i quattro estrattori e le ricostruzioni troncate su campioni reali. Il percorso us verifica solo l'effetto della logica di seduta statunitense sulle figure di apertura e sul VWAP.
* plans conserva il motore dei piani memorizzati, compresi i limiti di ricerca ed esito del progetto. Il punteggio storico viene calcolato a blocchi mensili su sei strumenti, con riferimento al 29 dicembre 2026. La modalità causale limita la finestra ai risultati già osservabili. I conteggi per segnale non impongono limiti di capitale. Il ritardo a piano fisso sposta la ricerca di ingresso conservando livelli e punteggi. La simulazione UI usa l'endpoint del backend con SQLite in memoria e le impostazioni del test di dicembre, senza dati Yahoo.
* results/filtri_a_piani_fissi.csv applica il validatore ai piani storici, richiede prezzo valido all'origine e mantiene lo stesso campione prima e dopo l'attesa. Il controllo session_r aggiunge ingresso e uscita in giornata e valorizza le scadenze alla chiusura della barra finale. Gli altri controlli a barre mantengono le scadenze del progetto e possono attraversare la notte.
* results/filtri_operativi.csv ricostruisce le decisioni sui singoli piani con il validatore, SPY della seduta precedente, distanza dal prezzo sulla chiusura di conferma e limiti di età. Usa l'intersezione degli universi attivi sui dati disponibili a 5m e 1h. I riepiloghi per timeframe includono anche la sensibilità chiamata operativo che a 1h accetta tutti e sei col provider Alpaca. Il modello non replica la selezione della sola ultima opportunità del server, eventuali preferenze di un utente, varianti promosse salvate in un DB, filtri ML o spread dal vivo. I risultati sono simulazioni di ricerca.
* singolo isola un rilevatore su sei simboli anche quando è bloccato. Un risultato vuoto non equivale a pareggio. I portafogli non si sommano. Ogni periodo riparte da 3.000 USD, massimo tre simboli, 1.000 USD e 15 USD di rischio nominale per posizione. Si riservano liquidità e posto dall'attivazione alla scadenza o ultima uscita, con priorità a forza, simbolo e nome. Il caso principale riapre la finestra di ricerca dopo la conferma, il controllo scadenza_iniziale mantiene il limite temporale per i pivot. Ordini limite, attraversamento del prezzo, un minuto di latenza, due obiettivi se la quantità lo consente. Stop prima dell'obiettivo in caso di dubbio. Lo stop progressivo D usa il prezzo di chiusura del minuto ed è attivo dal minuto seguente. Il prezzo di riferimento per i livelli resta quello del piano. Si liquida all'apertura dell'ultimo minuto o alla scadenza, con tetto di durata in minuti dal riempimento. Le lacune interne sono segnalate da missing, senza prezzi interpolati.
* Costi di scenario, 0,35 USD per ordine eseguito e 0,01% del controvalore su ogni lato. In stress 1 USD e 0,03%. two_fees applica due commissioni totali, project_cost 0,15% sull'ingresso. Le sensibilità ricalcolano gli stessi eseguiti. Dati a un minuto senza coda ordini, disponibilità titoli in prestito, esecuzioni parziali, fiscalità o cambio. Il calo massimo usa i saldi di fine giornata. resample_p05 e p95 derivano da 5.000 ricampionamenti mensili del netto già realizzato, senza rieseguire la gestione del capitale.
* legacy mantiene separati la formula di Monte Carlo v6, le due ricerche a 15m, le alternative e le varianti. Le varianti della griglia usano 20 barre di ricerca e 48 di durata per ogni scala, secondo il modulo originale. Il confronto congelato seleziona i profili sul periodo prima del 2026 ed esclude il tratto di confine. I test su dati già esaminati sono diagnostici. Nessun risultato rappresenta una previsione.
