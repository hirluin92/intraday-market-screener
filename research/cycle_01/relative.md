# Confronti fra strumenti

Le 14 regole producono 122 combinazioni con i 22 strumenti del campione. Ogni segnale apre una posizione sul solo strumento indicato, senza copertura. Gli orari sono di New York e si riferiscono alla **decisione**. Il simulatore lascia trascorrere una barra completa di 30 minuti, entra all'apertura successiva e applica il limite di un primo ingresso per strumento, regola e giorno. L'uscita è all'apertura dell'ultima barra. Con chiusura alle 13:00, l'ultima decisione ammessa è alle 11:30.

Il rendimento è la variazione percentuale semplice fra apertura delle 09:30 e chiusura della barra. I divari sono in punti percentuali. La tabella specifica gli acquisti. Per le vendite allo scoperto si invertono segni e posizioni in classifica, mantenendo i vincoli sui valori assoluti. I nomi nel codice hanno prefisso `rel_`.

| Regola | Decisione | Strumento e condizione di acquisto |
|---|---|---|
| contro_spy | 10:30 | Strumento in rialzo di almeno 0,25% mentre SPY perde almeno 0,25%. |
| rientro_spy | 11:00–12:30 | Alle 10:30 lo strumento perde almeno 0,60 punti rispetto a SPY. Si acquista quando lo svantaggio scende da oltre metà a metà o meno del valore iniziale, restando positivo. |
| impulso_beta | 11:30 | Rendimento superiore alla stima lineare su SPY di almeno 1,5 volte la deviazione residua, con deviazione minima di 0,15 punti. Si stimano pendenza e intercetta sui rendimenti allo stesso orario delle 40 sedute precedenti complete di quel dato. |
| gap_divergente | 10:00 | Il rendimento dalla chiusura precedente delle 16:00 all'apertura è almeno 0,75 punti sotto SPY. Nella prima mezz'ora lo strumento recupera almeno 0,25 punti rispetto a SPY senza colmare il divario. Si salta il giorno dopo una chiusura anticipata. |
| settore_guida | 10:30 | Primo settore, in rialzo di almeno 0,40% e almeno 0,35 punti sopra la mediana dei settori, con SPY positivo. |
| rotazione_settori | 12:30 | Settore sotto la mediana alle 10:30, poi fra i primi due e almeno 0,25 punti sopra la nuova mediana. |
| diffusione_settori | 11:30 | SPY in calo di almeno 0,05% mentre sale almeno il 60% dei settori disponibili. Si acquista SPY. |
| ciclici_difensivi | 11:00 | Uno dei quattro indici entro ±0,25% se i ciclici superano i difensivi di almeno 0,30 punti in media. |
| ritardo_indici | 10:30 | L'indice rimasto indietro di almeno 0,25 punti rispetto al più debole degli altri tre, tutti in rialzo di almeno 0,20%. |
| scia_settore | 11:00 | Azione entro ±0,20 punti da SPY quando il suo settore sale e supera SPY di almeno 0,35 punti. |
| estremi_azioni | 11:30 | Ultima azione in classifica, almeno un punto sotto la mediana, con rendimento dall'apertura migliorato di almeno 0,20 punti nell'ultima mezz'ora. |
| diffusione_azioni | 12:00 | QQQ entro ±0,25% se almeno quattro azioni salgono di almeno 0,20%. |
| tassi_crescita | 10:30 | QQQ e XLK, separatamente, se TLT sale di almeno 0,20% e QQQ supera DIA di almeno 0,20 punti. |
| doppio_rifugio | 11:00 | GLD e TLT, separatamente, quando entrambi salgono di almeno 0,20% e SPY perde almeno 0,20%. |

Le prime quattro regole si applicano a QQQ, IWM, DIA, agli 11 ETF settoriali e alle cinque azioni. Gli indici sono rappresentati da SPY, QQQ, IWM e DIA. Per i ciclici si usa la media semplice di XLY, XLI, XLF e XLB (almeno tre), per i difensivi quella di XLV, XLP e XLU (almeno due). AMD, NVDA e AAPL si confrontano con XLK, AMZN e TSLA con XLY. Sono abbinamenti fissi di ricerca.

Le classifiche richiedono almeno otto ETF settoriali o quattro azioni. Un pareggio al confine esclude tutti i pari merito se mancano posti. Le osservazioni mancanti non si riempiono. Per ripetere le verifiche sintetiche, eseguire `python -m unittest test_relative` dalla cartella del modulo.
