# TSLA, controllo sui prezzi esposti

Specifiche fissate prima del recupero delle quotazioni. Si riusano i 139 acquisti già osservati dal 2025 al 28 dicembre 2026 per la regola `g_overnight` su TSLA. Nelle 20 sedute precedenti, il prodotto dei rapporti tra apertura e chiusura precedente superava 1 e il prodotto dei rapporti tra chiusura e apertura era inferiore a 1. Le date provengono dal file orari_notte_giorno.csv del primo ciclo e non si ricalibrano in base ai prezzi. Lo stesso campione è stato esaminato in precedenza. Questa è una prova di sensibilità, senza nuova conferma indipendente.

## Quotazioni e orari

Si parte dal calendario UTC di mercato in calendario.csv, includendo i giorni di chiusura anticipata. Ingresso alle 09.31 di New York più 500 millisecondi, uscita 500 millisecondi dopo l'inizio dell'ultimo minuto della seduta regolare. Per ogni lato si richiedono ad Alpaca Paper Trading le prime 10 quotazioni storiche di TSLA, feed SIP, ordinamento crescente, da quell'istante incluso fino a cinque secondi dopo. La prima quotazione con data e ora nella finestra, prezzi e quantità positive, bid strettamente inferiore all'ask è quella di riferimento. Se la prima è invalida, si esaminano in ordine le successive tra le dieci. Senza una coppia valida la data resta esclusa e documentata. Non si pesca nelle pagine successive e non si usano prezzi sostitutivi.

Si compra all'ask e si vende al bid. Una quotazione è un aggiornamento osservato e non garantisce esecuzione, priorità in coda, disponibilità per quantità frazionarie o tempi di trasmissione. Si conservano i codici di condizione senza interpretarli e non si ricostruisce il portafoglio ordini. Non si invia alcun ordine.

## Costi, capitale e controlli

Per ciascuna data si espongono 1.000 USD frazionabili e, separatamente, il massimo numero intero di azioni per un controvalore iniziale entro 1.000 USD, prima dei costi. Nessun reinvestimento. Fissata la quantità, si riporta il risultato lordo, il netto con 0,70 USD complessivi di commissione, il netto con gli stessi 0,70 USD e un ulteriore punto base su entrambi i controvalori, e lo scenario severo con 2 USD e tre punti base per lato. Bid e ask incorporano già il prezzo esposto sui rispettivi lati. Lo scarto aggiuntivo è un'ipotesi di esecuzione peggiore.

Per i medesimi giorni si calcola anche il risultato usando l'apertura dei due minuti, da scambi storici SIP, con quantità ricalcolata ai rispettivi prezzi. L'apertura di una barra si può riferire a un istante differente dalla quotazione. La differenza fra i risultati non misura soltanto lo spread. Si confrontano inoltre le stesse due aperture di minuto nelle sedute senza segnale di acquisto, senza scaricare quotazioni per queste sedute. Questo gruppo può includere segnali ribassisti. La media è per singola operazione simulata. I periodi aggregati e i singoli anni si sovrappongono. La perdita massima dal picco è in USD a posizioni chiuse, compreso lo zero iniziale. Il totale senza tre giorni esclude i tre risultati migliori del periodo.

## Riproduzione

Dalla cartella del secondo ciclo, con Python 3.12, pandas e NumPy, eseguire `python -m unittest test_tsla` e `python tsla.py --root . --output esiti`. I dati privati in quotes permettono il ricalcolo senza collegarsi al conto. Il file fonti.csv è ricavato dallo storico SIP al minuto di TSLA, comprese le sedute del blocco di dicembre, confrontato per gli acquisti con le colonne entra ed esce del primo ciclo. Si conservano solo i prezzi necessari e gli orari UTC.

## Come leggere i risultati

- `tsla_quote.csv` conserva la richiesta e il primo aggiornamento valido per ciascun lato. Il ritardo in millisecondi parte dall'istante minimo ammesso, già spostato di mezzo secondo. La colonna `scarto_avverso_bp` è positiva quando, rispetto all'apertura del minuto, l'ask di ingresso è più alto oppure il bid di uscita è più basso.
- `tsla_operazioni.csv` contiene le singole simulazioni e `tsla_riepilogo.csv` le statistiche associate. Le colonne `sole_commissioni`, `netto` e `stress` rappresentano risultati dopo costi, in USD. Ogni scenario usa le stesse quantità. Il calo massimo è riportato come importo positivo.
- `quote_segnale` usa le coppie ask e bid valide. `minuti_appaiati` usa le aperture dei minuti sulle stesse date. `minuti_segnale` usa tutti gli acquisti del primo ciclo e può quindi coincidere con il gruppo precedente. `minuti_senza_acquisto` considera le altre sedute. Questi gruppi servono per il confronto e non vanno sommati. Il numero di giorni cambia fra gruppi, quindi il confronto più diretto è tra le medie per operazione.
- L'intera serie appartiene allo stesso titolo e le finestre di venti sedute si sovrappongono. Eventuali differenze fra gruppi possono dipendere anche da esposizioni a periodi o eventi diversi. Non è stato eseguito un test statistico aggiuntivo su questa regola già osservata.
