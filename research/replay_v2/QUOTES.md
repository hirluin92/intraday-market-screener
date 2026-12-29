# Verifica su singole quotazioni

Serve a capire se, dopo il segnale, c'era qualcuno disposto a vendere al prezzo d'acquisto e poi a ricomprare al prezzo d'uscita. Il programma riproduce un solo ordine di acquisto per volta. Non si collega al conto.

## Prova ripetibile

Dalla radice del progetto, con Python 3.11, PyArrow e le dipendenze del modulo SIP, usa i due campioni pubblici di [Stock Data Archive](https://stockdataarchive.com/free-intraday-data/). Scarica nella stessa cartella i file [AAPL_2026-11-09_1min.parquet](https://stockdataarchive.com/samples/AAPL_2026-11-09_1min.parquet) e [AAPL_2026-11-09_quotes.parquet](https://stockdataarchive.com/samples/AAPL_2026-11-09_quotes.parquet). Il programma verifica le impronte delle copie usate per questo esempio.

```bash
python -m unittest research.replay_v2.test_quotes
python -m research.replay_v2.prova_quote --data percorso_campioni
```

Per ogni intervallo di cinque minuti, escluso il primo, il test usa soltanto i cinque minuti precedenti per definire il piano. Ipotizza due azioni acquistabili al massimo alla media fra minimo e chiusura precedente, arrotondata al centesimo. La distanza dello stop è lo 0,1% del limite, arrotondata al centesimo. Le due vendite sono previste a una e due volte questa distanza sopra il limite. L'ingresso scade dopo un minuto. L'uscita di quanto rimane inizia cinque secondi prima del termine dell'intervallo. Sono 77 esperimenti separati, indipendenti dai pattern del progetto.

Nella giornata del 9 novembre 2026 ci sono 506.533 aggiornamenti di prezzo nella sessione ordinaria. Il filtro del test conserva 501.781 aggiornamenti. Richiede i codici conditions e indicators uguali a 1, prezzi e quantità positivi, prezzo d'acquisto del mercato strettamente inferiore al prezzo di vendita e ritardo fra evento e diffusione SIP da zero a un secondo. Questi criteri valgono solo per il campione indicato.

| Ritardo iniziale ipotizzato | Chiuse | Senza acquisto | Lordo USD | Commissioni USD | Netto USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 s | 32 | 45 | 2,12 | 26,25 | −24,13 |
| 1 s | 32 | 45 | 2,12 | 26,25 | −24,13 |
| 5 s | 32 | 45 | 2,16 | 26,25 | −24,09 |

A un secondo ci sono 32 ordini d'ingresso e 43 ordini d'uscita con almeno un'esecuzione. Il costo ipotizzato è 0,35 USD per ordine. La differenza fra prezzo d'acquisto e vendita è già nei prezzi usati. Una giornata di esempi non misura la redditività di una strategia.

## Regole e limiti

- `quotes.replay(plan, quotes)` riceve livelli espressi come Decimal, quantità in azioni intere e tempi UTC in nanosecondi. Il chiamante imposta limiti di seduta, orario del segnale, ritardo, scadenza, avvio dell'uscita e termine escluso. Gli aggiornamenti devono essere univoci e crescenti. Si aspetta un nuovo prezzo dopo l'attivazione, senza riutilizzare dati precedenti.
- `limit` richiede un'offerta di vendita compatibile. `ioc` tenta l'acquisto solo sul primo aggiornamento e cancella il residuo. `stop_limit` richiede prima un'offerta sotto la soglia e poi un attraversamento verso l'alto, entrambi dopo l'attivazione. Da quel momento il limite resta fino a scadenza. È una regola sperimentale, il metodo di attivazione effettivo va verificato sul contratto TWS.
- Lo stop e le uscite usano il prezzo di chi compra sul mercato, anche se il primo prezzo dopo lo stop è molto peggiore. Ogni uscita cancella il residuo in acquisto. Il primo obiettivo riceve metà delle azioni già comprate arrotondata per difetto, con minimo una. Il secondo riceve il resto. Se c'è un solo obiettivo, prende tutto. Dopo uno stop o un'uscita a tempo si continua a vendere anche con prezzi successivi.
- Una quantità già usata sullo stesso lato resta consumata fino al cambiamento di prezzo. A parità di prezzo sono disponibili solo le quantità che superano il totale già usato. I due obiettivi condividono la quantità osservata. Si paga una sola commissione fissa per ciascun ordine con eseguiti, anche se completato in più parti.
- I risultati distinguono assenza di prezzi validi, mancato ingresso, piano invalidato, posizione aperta e posizione chiusa. Se manca un prezzo per liquidare tutto entro la fine, il risultato economico rimane sconosciuto. La prova non comunica un utile aggregato se rimangono posizioni aperte.
- La quantità esposta nel campione è trattata come numero di azioni. La priorità in coda, l'impatto dell'ordine, i ritardi delle protezioni e le cancellazioni in transito sono ignoti. Si ipotizza accesso immediato alla quantità mostrata dopo il ritardo iniziale. Il massimo intervallo senza aggiornamenti validi durante i piani della prova arriva a circa 5,05 secondi. Nessun prezzo viene inventato durante tali interruzioni, che possono nascondere attraversamenti.

## Quotazioni storiche da Alpaca

La funzione `quotes.sip_quotes(path, symbol, shares_per_unit=..., accepted_conditions=...)` legge il file quotes.csv prodotto da sip.py. Imposta esplicitamente le azioni per unità di quantità e l'insieme di tuple dei codici ammessi in base a fornitore, periodo e strumento. Ad esempio `{()}` accetta solo aggiornamenti senza codici. Non applicare automaticamente un fattore 100. In caso di più aggiornamenti allo stesso nanosecondo l'intero istante è considerato ambiguo e inutilizzabile. Qui il timestamp SIP è l'unico tempo osservabile, quindi la latenza dalla sede di negoziazione resta ignota. Il chiamante deve verificare che la finestra copra l'intera operazione.
