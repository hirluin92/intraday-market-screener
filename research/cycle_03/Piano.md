# Ciclo 3 • Sequenze riconoscibili entro le 10.30 di New York

Il 29 dicembre 2026 fissiamo le regole prima di confrontarne i rendimenti. Il lavoro è retrospettivo. Il gruppo A (AAPL AMD AMZN NVDA TSLA) e SPY sono stati oggetto di prove precedenti. Il gruppo B (ABNB PLTR SHOP UBER) è una verifica su altri titoli scelti oggi, non un periodo futuro. Date e rischi sistematici sono condivisi. Gruppo A dal 2020, B dal 2023, fine 28 dicembre 2026. Solo sedute intere. Sviluppo 2020–22, controllo 2023–24, resoconto principale 2025–26.

## Prima ora

Si osservano 12 barre di 5 minuti a partire dalle 09.30, numerate da 1. Il segnale è fissato al termine della dodicesima. Serve una prima ora completa per titolo e SPY. Nessun prezzo successivo partecipa alla scelta. Ingresso teorico all'apertura delle 10.35 e uscita all'apertura delle 15.30. Ulteriore uscita alle 11.30 solo descrittiva. Nessun rimpiazzo se manca un prezzo. Controvalore 1.000 USD frazionabile, senza leva né reinvestimento. Costo 0,70 USD più 0,01% del valore scambiato su ciascun lato. Stress 2 USD più 0,03% per lato. Le vendite allo scoperto sono solo diagnostiche. Disponibilità, margine e prestito non verificati.

Le definizioni seguenti sono per acquisto. L'altra direzione inverte il segno dei prezzi e scambia massimi e minimi. R è l'ampiezza dei primi 15 minuti (deve essere positiva), H e L gli estremi. W è il VWAP cumulato da barre con volumetria, incluso il periodo di osservazione appena concluso. Le soglie in percentuale si riferiscono al prezzo di apertura positivo del titolo.

1. **Rottura**. Esiste una chiusura sopra H dopo i primi 15 minuti e la dodicesima chiude sopra H.
2. **Ritorno sul livello**. Prima chiusura sopra H, poi in un'altra barra minimo fra H−0,20R e H+0,10R con chiusura sopra H. Una barra ancora successiva chiude sopra il massimo della barra di test. Anche la dodicesima chiude sopra H.
3. **Ritorno confermato**. Il caso 2 e SPY positivo nella prima ora, con chiusura sopra il proprio VWAP.
4. **Falsa rottura**. Una chiusura sotto L nelle barre 4–11, poi chiusura della dodicesima nella metà alta del range iniziale, sopra la metà e non oltre H.
5. **Recupero VWAP**. Alla sesta barra prezzo sotto W di almeno 0,20% dell'apertura, passaggio sopra W entro la decima barra, ultime due chiusure sopra il rispettivo W e W finale superiore a quello della decima.
6. **Bandiera**. Prime tre barre in rialzo complessivo di almeno 0,5% dell'apertura. Barre 4–6 con massimi non superiori a H e minimi sopra il punto medio del corpo dei primi 15 minuti. Dodicesima chiude sopra H.
7. **Doppio minimo**. Due minimi locali stretti tra la seconda e l'undicesima barra, entrambi confermati dalle immediate vicine. Distanza di almeno tre barre, differenza massima 0,15% dell'apertura. Massimo intermedio di almeno 0,30% dell'apertura sopra il più alto dei due minimi. Ultima chiusura sopra quel massimo.

## Confronti fissati

Per ciascun gruppo, regola e verso un conto separato, una sola scelta al giorno fra i segnali, con priorità alfabetica ruotata di un posto per seduta intera a partire dal 2 gennaio 2020. Conservare anche ogni combinazione titolo e configurazione. Comparare con lo stesso titolo e stessa direzione nelle giornate senza il segnale, stessi orari, pesi in base alle frequenze dei titoli selezionati. Separare i giorni di ritorno con e senza conferma di SPY. I conti non si sommano.

Tre selettori solo long per gruppo. Il primo sceglie ogni gennaio una regola per ciascun titolo su tutti i suoi anni precedenti, almeno 40 casi, maggiore media netta positiva e almeno due anni di dati. Parità per numero di regola, poi rotazione fra titoli. Due regressori ad alberi (HistGradientBoostingRegressor, 60 iterazioni, 7 foglie, min 50 casi, learning rate 0,05, regolarizzazione L2 10, nessun arresto anticipato, seme 20261229) stimano il netto long alle 15.30 su tutte le giornate del gruppo A degli anni precedenti. Variabili base di prima ora del titolo e di SPY (rendimenti, range, posizione, distanza VWAP, distribuzione volumi). Il secondo aggiunge le 14 configurazioni. Un titolo al giorno con stima maggiore di 1 USD, priorità alla previsione più alta. Nessuna ottimizzazione. Valutazione dal 2023 per entrambi i modelli, senza usare il gruppo B per apprenderne i coefficienti.

Per approfondire una regola nel singolo gruppo si richiedono almeno 50 eseguiti nel biennio finale, netto positivo in ciascun anno, saldo positivo a costi maggiorati e anche togliendo i tre giorni migliori, nonché media superiore ai controlli senza segnale quando disponibili. Controllo esplorativo con 50.000 inversioni comuni del segno dei 24 mesi (seme 20261229), massimo su conti e combinazioni individuali delle 14 configurazioni, statistica somma mensile divisa per norma euclidea del vettore mensile, soglia unilaterale corretta 0,05. Limiti di indipendenza e simmetria dei mesi e selezione retrospettiva. I risultati non convalidano un'esecuzione reale.

## Rami descrittivi separati

Tre prove ETF alle 11 su forza o ritardo rispetto a SPY, con correlazione stimata nelle precedenti 60 sedute. Per 64 trimestrali già censite si confrontano prosecuzione e rientro della prima mezz'ora con cinque precedenti simili. Questi rami sono separati dal controllo statistico e non possono promuovere una regola. Protocolli specifici nei rispettivi documenti. Nessun ordine o monitoraggio.
