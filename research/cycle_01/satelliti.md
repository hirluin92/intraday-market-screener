# Due verifiche secondarie

Specifiche fissate prima del calcolo dei risultati, in aggiunta al punto 3 di Piano.md. Queste prove descrivono i campioni e rimangono fuori dalla selezione, dal conto simulato e dal test statistico principale. Le operazioni di regole sovrapposte possono essere identiche.

## Ipotesi comuni

- Sedute intere di New York dalle 09.30 alle 16.00 dal 2 gennaio 2020 al 28 dicembre 2026. Si usa il calendario UTC in calendario.csv. Si escludono le sedute abbreviate. Le 19 date nel blocco di dicembre 2026 dello storico a un minuto, tenute da parte nel vecchio archivio, entrano nel nuovo studio tranne la mezza giornata.
- Ogni operazione teorica impegna 1.000 USD frazionabili e si chiude in giornata. Un movimento favorevole dell'1% genera 10 USD lordi. Il costo base ammonta a 0,70 USD più lo 0,01% della somma dei controvalori di ingresso e uscita. Nella prova più onerosa si sottraggono 2 USD e lo 0,03% della stessa somma. Non si reinveste. Niente stop o leva. L'uscita in chiusura approssima l'ultimo prezzo prima delle 16.00 e non assicura un'esecuzione a quel prezzo.
- Valori in USD. Le medie si riferiscono alle operazioni effettivamente simulate. Per le differenze tra gruppi si usa la media dei due titoli in ciascun gruppo. Le somme contabili di operazioni contemporanee non misurano il risultato di un conto da 1.000 USD. Nessuna prova misura la disponibilità a prestito.
- Periodi come nel piano. Sviluppo fino al 2022, verifica nel 2023 e 2024, confronto nel 2025 e 2026, con i due anni mostrati anche separatamente. Le righe temporali sovrapposte non si sommano.

## Rotture di apertura

SPY, AAPL, AMD, AMZN, NVDA e TSLA. Per ciascuno, sui dati grezzi a un minuto, si calcolano massimo e minimo dei primi 5 o 15 minuti completi. Dalla barra successiva conta la prima chiusura di minuto strettamente esterna all'intervallo, fino a quella delle 10.30 incluse. Si acquista se la rottura è rialzista. Se è ribassista la prova in acquisto salta il giorno. Si calcola a parte l'operazione corta puramente diagnostica. Dopo la chiusura della barra di segnale si attende un minuto intero e si entra all'apertura del minuto successivo. Esempio pratico per l'intervallo di cinque minuti, con la prima rottura possibile nella barra 09.35–09.36, l'ingresso più precoce è alle 09.37. Uscita all'apertura delle 15.30. Un solo segnale per titolo, finestra e giorno.

La variante filtrata richiede un controvalore scambiato nell'intervallo iniziale almeno pari a 1,5 volte la mediana delle 20 sedute precedenti, anche se abbreviate. Il controvalore è la somma dei prodotti tra volume e VWAP comunicato per ciascun minuto. Il confronto in dollari limita i salti artificiali dei volumi in azioni in occasione dei frazionamenti. Servono tutti e 20 gli intervalli precedenti. La variante priva di filtro parte dal primo giorno.

Una lacuna dalla prima barra fino alla rottura impedisce di determinare il primo segnale. Con una lacuna al prezzo di entrata o uscita si registra l'operazione non misurabile. Nessun recupero di una rottura più tardiva. Non si scartano sedute per lacune su barre inutilizzate.

## Ultima mezz'ora

Due panieri fissi. Le cinque azioni AAPL, AMD, AMZN, NVDA, TSLA e, separatamente, gli undici ETF di settore XLK, XLF, XLE, XLV, XLY, XLP, XLU, XLI, XLB, XLRE, XLC. Si ordina il rendimento semplice tra apertura delle 09.30 e ultimo prezzo prima delle 15.00, sulla barra delle 14.59 per le azioni o delle 14.30 per gli ETF. Alle 15.30 si comprano, in due prove distinte, i due strumenti con rendimento più alto o i due con rendimento più basso. Si esce alla fine della barra conclusiva, rispettivamente quella delle 15.59 e delle 15.30. Le due posizioni contemporanee richiedono 2.000 USD per gruppo. Si confrontano i gruppi per singola posizione da 1.000 USD e si riporta anche lo scarto tra le loro medie per data. Questo scarto non simula una posizione lunga e corta.

Per ordinare serve l'intero paniere alle 09.30 e alle 15.00. In caso di parità al confine tra il secondo e il terzo posto, dall'alto o dal basso, si salta il confronto. Per il confronto appaiato devono essere osservabili l'ingresso e l'uscita dei quattro titoli scelti. Le esclusioni per prezzi futuri mancanti sono conteggiate a parte e possono introdurre distorsione. Non si sostituiscono i titoli mancanti. Le lacune che non riguardano i prezzi utilizzati non bloccano il confronto.

## Riproduzione

Dalla cartella dello studio, con Python 3.12, pandas 2.2.3 e NumPy 2.3.5, usare i seguenti comandi. L'archivio privato originale deve essere disponibile nel percorso indicato. I file annuali in chunks hanno righe senza intestazione con inizio barra UTC, apertura, massimo, minimo, chiusura e volume. Il parametro facoltativo `--parziale` serve solo per le prove tecniche durante la raccolta. I file annuali completamente assenti restano mancanti.

```bash
python -m unittest test_satelliti
python satelliti.py --zip ../Alpaca-SIP-2020-2026.zip --chunks chunks --calendario calendario.csv --output esiti/satelliti
```

I file operazioni_orb.csv e operazioni_ultima.csv riportano le singole simulazioni. I corrispondenti riepiloghi hanno prefisso riepilogo_. Il file riepilogo_orb_insieme.csv raggruppa le operazioni dei sei simboli per variante e direzione. Ogni eseguito pesa allo stesso modo, anche se ci sono più posizioni aperte contemporaneamente. Il numero di giorni conta le date con almeno un eseguito nel gruppo. Il file confronto_ultima.csv contiene le differenze giornaliere e riepilogo_scarti.csv le medie per periodo. Il file copertura.csv conta per fase i motivi di inclusione o esclusione. Per le esclusioni dovute a lacune del giorno o a parità si possono consultare le date in esclusioni_dati.csv. Il programma ricalcola i risultati da prezzi e quantità e verifica che le operazioni filtrate siano un sottoinsieme esatto di quelle senza filtro. Ingressi, decisioni e uscite sono espressi nell'ora locale di New York. Per un'uscita alle 16.00 si intende l'ultimo prezzo della barra appena conclusa.
