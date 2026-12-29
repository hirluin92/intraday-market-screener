# Intraday • Secondo ciclo

Laboratorio offline per verificare la trasferibilità di un segnale fra azioni, l'effetto della scelta dei settori, i regimi di mercato, due modelli predittivi, le rotture di apertura e i prezzi di esecuzione. Il laboratorio non importa il backend né si connette a un broker. Non servono chiavi. I prezzi, le quotazioni, i registri degli eventi e le simulazioni rimangono nel pacchetto privato esterno al repository.

## Riproduzione

Per lo studio del 29 dicembre 2026 sono stati utilizzati Python 3.12, NumPy 2.3.5, pandas 2.2.3 e SciPy 1.17.0. Su sistemi privi di database IANA installare anche tzdata per America/New_York. I calendari NYSE sono forniti nel pacchetto dati.

Dalla cartella del modulo, dopo aver estratto l'archivio privato e indicando due percorsi distinti, eseguire il comando seguente. La destinazione deve essere nuova o vuota. Si può usare un percorso assoluto anche su Windows.

```bash
python ripeti.py --root /percorso/dati --output /percorso/nuovo-calcolo
```

Per eseguire solo i test sintetici basta `python -W error -m unittest discover -v`. Per controllare le tabelle principali già pronte senza ripetere l'addestramento, usare `python audit2.py --root /percorso/dati --output /percorso/dati/esiti`. L'audit ricostruisce segnali e priorità dalle barre e dalle stime archiviate. Per il controllo completo delle stime usare ripeti.py.

## Come leggere la ricerca

- [Protocollo principale](Piano.md). Dieci conti alternativi. Un solo titolo selezionato per conto e per giorno di negoziazione, con quantità anche frazionaria. Il metodo per le parità ruota in ordine alfabetico usando il calendario fisso dal 4 gennaio 2016, data con spostamento zero. Ciascun conto ha il proprio universo completo. Non sommare i profitti dei conti.
- [Modelli e causalità](modelli.md). Regressione ridge e 100 vicini storici. Ogni previsione esclude gli strumenti nuovi dal campione di stima. [Studio sulla separazione tra notte e giorno](https://personal.lse.ac.uk/polk/research/TugOfWar.pdf). La regola di recupero è un adattamento esplorativo, non una replica dell'articolo.
- [Eventi](fonti_eventi.md). Le 64 trimestrali sono etichette descrittive. Il filtro del premercato riguarda i volumi ed è distinto dalla presenza di una notizia. Lo studio di [Zarattini, Barbon e Aziz](https://alexandria.unisg.ch/entities/publication/ab50f49b-4d5c-4aa8-aaa1-af7a4c131008) usa un universo molto più ampio.
- [Tesla](tsla.md) e [quotazioni sulle rotture](esecuzioni.md). L'acquisto usa l'ask e la vendita il bid osservati. Lo slittamento aggiuntivo è una penalizzazione separata. Il confronto non dimostra l'effettiva disponibilità dei prezzi per l'ordine desiderato. Si vedano [barre](https://docs.alpaca.markets/us/reference/stockbars), [quotazioni](https://docs.alpaca.markets/us/reference/stockquotesingle-1) e [limiti della simulazione](https://docs.alpaca.markets/us/docs/paper-trading).
- [Controllo su anni precedenti](Antecedente.md). Verifica supplementare decisa dopo il confronto primario. Non cambia la graduatoria, la soglia statistica o la definizione dei filtri.
- Il confronto multiplo considera i dieci conti principali insieme. Le inversioni casuali dei segni mensili sono un controllo esplorativo. Per il problema di selezione fra molte strategie si veda [Sullivan, Timmermann e White](https://onlinelibrary.wiley.com/doi/10.1111/0022-1082.00163). Gli intervalli in incertezza.csv provengono da 20.000 estrazioni con ripetizione dei 24 mesi (seme 20261230) e mostrano i quantili 2,5% e 97,5%. Il confronto con il conto base usa per ciascuna estrazione gli stessi mesi per entrambi.

## Dati d'ingresso

La radice privata contiene sedute.csv, calendario.csv, le tre liste JSON identiche a quelle del modulo e i dati seguenti.

- ref/ contiene i prezzi giornalieri SIP per i filtri. Il suffisso split indica rettifica per frazionamenti, raw indica i prezzi grezzi. Per il vecchio simbolo BK la serie prosegue con BNY dalla data del cambio. Le eventuali distribuzioni e scissioni non vengono trattate come frazionamenti.
- minutes/ e antecedente/minutes/ contengono le barre SIP grezze di un minuto necessarie alle simulazioni. I campi senza intestazione sono inizio UTC, apertura, massimo, minimo, chiusura, volume e VWAP. Si conservano solo i minuti dal premercato alle 10.31 incluse e gli inizi delle barre a 30 minuti e un minuto dal termine. Ogni gruppo indicizzato copre al massimo dieci sedute. I file .ok sono riepiloghi di acquisizione. Per MU nei due ultimi gruppi del 2026 sono unite due richieste per gruppo per rispettare il limite di pagina. I file spy_minuti.csv contengono le aperture di riferimento nei minuti ammissibili. Una barra mancante non equivale a prezzo invariato o volume nullo.
- quotes/ conserva i prezzi di riferimento e gli aggiornamenti di quotazione di Tesla. book/ contiene i controlli su aperture e trimestrali. events/ include le fonti pubbliche e la collocazione temporale. Le fasce orarie dei risultati sono locali di New York. Gli orari tecnici delle richieste sono in UTC.
- esiti/ contiene i risultati originali. conti.csv e controllo.csv sono i riepiloghi principali. operazioni.csv include anche scelte senza prezzo misurabile. Un campo vuoto sul risultato va distinto da zero. Le righe di segnali_giorno.csv e segnali_apertura.csv possono essere contemporanee. Le medie per titolo, settore e regime descrivono tutte le opportunità. La colonna inizio è l'orario teorico, non l'istante di un riempimento garantito. Le directory dei controlli e le tabelle con prefissi tsla e book si leggono con le rispettive note di metodo.
