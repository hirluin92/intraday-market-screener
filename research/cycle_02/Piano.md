# Secondo ciclo • trasferibilità dei segnali

29 dicembre 2026. Ipotesi principali fissate prima del calcolo dei risultati sui nuovi simboli. Ricerca retrospettiva. I 36 titoli, scelti oggi, non compaiono fra i 94 titoli del ciclo 1. I settori, le date e i fattori di rischio sono in parte condivisi. Le prove misurano il trasferimento tra titoli, non costituiscono un test prospettico e il campione non include sistematicamente i delistati. Le etichette settoriali sono convenzioni fisse di ricerca.

## Regola giornaliera

Si mantengono le condizioni di g_overnight. Per la seduta t si guarda alle ultime 20 sedute fino a t−1. Si compra se la somma dei logaritmi di apertura / chiusura precedente è positiva e quella di chiusura / apertura è negativa. Ingresso teorico all'apertura di t e uscita alla chiusura di t. I prezzi dei segnali sono rettificati per frazionamenti. Si controllano anche i risultati con prezzi grezzi. Nessuna esposizione notturna. Storico dal 2016, prova intermedia su 2023–24 e finale su 2025–28 dicembre 2026.

Si confrontano sei conti separati sui 36 nuovi titoli. Ogni filtro si applica al segnale base, senza combinare filtri diversi.

1. Nessun filtro.
2. Settore. Tenere solo i due settori con media netta per operazione maggiore fra i sei, misurata esclusivamente sulle azioni dei vecchi gruppi fino al 2022 o al 2024. Parità sciolte per nome. La media comprende anche i settori negativi in graduatoria. Verifica intenzionalmente forzata della trasferibilità del rango.
3. Trend. Rendimento logaritmico cumulato di SPY sulle 20 sedute precedenti diviso per la somma dei suoi valori giornalieri assoluti almeno +0,25. Per l'analisi dei regimi, valori fino a −0,25 indicano discesa, quelli intermedi lateralità.
4. Volatilità. Deviazione standard campionaria dei 20 rendimenti logaritmici giornalieri precedenti di SPY moltiplicata per radice di 252, almeno 20% annuo.
5. Regressione ridge con previsione netta positiva.
6. Media netta positiva dei 100 casi storici più vicini. Le due stime sono descritte in modelli.md. Non si scelgono le soglie in base ai risultati.

## Rotture iniziali

Sulle otto azioni in minuti.json, usare solo sedute intere dal 2025. Prima chiusura di minuto fuori dall'intervallo dei primi cinque minuti entro le 10.30 di New York. Se ribassista nessun acquisto. Attendere un minuto completo dopo la rottura, entrare all'apertura del minuto successivo ed uscire all'apertura delle 15.30. Interrompere se ci sono lacune prima del segnale. Dal 18 novembre 2024 si raccolgono i dati per le medie mobili. Le quattro prove principali sono le seguenti.

7. Senza filtro di attività.
8. Con controvalore dei primi cinque minuti almeno 1,5 volte la mediana delle 20 sedute precedenti, anche brevi, come nel ciclo 1.
9. Con controvalore nel premercato dalle 04.00 alle 09.30 escluse almeno doppio della mediana delle 20 sedute precedenti. Servono almeno cinque barre valide per ogni premercato considerato. Il feed può non avere barre nei minuti senza scambi ammissibili. Una finestra con meno di cinque barre resta sconosciuta.
10. Entrambi i filtri 8 e 9.

Il controvalore è la somma dei prodotti fra volume e VWAP di minuto. Le notizie e i risultati trimestrali sono etichette descrittive separate, senza selezione ottimizzata. Una data priva di etichetta non prova l'assenza di eventi. Per le trimestrali e le altre notizie includere solo quelle collocabili prima dell'apertura usando l'orario disponibile. Esaminare in parallelo i 139 segnali TSLA già noti con quotazioni di acquisto e vendita, senza includerli in graduatoria.

## Vincoli comuni e valutazione

Una posizione acquistata per seduta per conto, 1.000 USD frazionabili e nessun reinvestimento. Costi di 0,70 USD più 1 punto base per lato, stress di 2 USD più 3 punti base per lato. I conti non si sommano. Ha priorità il primo ingresso, poi si usa l'elenco alfabetico dei simboli ruotato ogni seduta di un posto a partire dalla prima data in sedute.csv, anche in caso di giornate senza ordini. La scelta non conosce l'uscita né la presenza di un prezzo successivo. Non si sostituiscono operazioni non valutabili. Confronti con liquidità a zero, segnale senza filtro e SPY negli stessi giorni e orari. I rendimenti individuali e le analisi di settore o di regime possono contenere segnali simultanei e non sono conti.

Nel periodo finale servono almeno 50 eseguiti, netto positivo in entrambi gli anni, totale positivo anche nello stress e, separatamente, tolte le tre giornate migliori. I sei conti giornalieri devono inoltre risultare positivi nel periodo intermedio. I quattro conti sulle aperture non hanno verifica intermedia su questi titoli. Si verifica il risultato netto rispetto a zero con 50.000 inversioni casuali dei segni dei 24 mesi (seme 20261229). Per ogni inversione si applicano gli stessi segni a tutti i conti e si usa il massimo tra le dieci somme mensili divise ciascuna per la propria norma euclidea. Valore p a una coda con correzione +1 e soglia 0,05. Per chi non opera la statistica è zero. Verifica condizionata alla simmetria e indipendenza dei mesi, senza correzione per i cicli precedenti. Non si ottimizzano né si promuovono strategie sul capitale reale.

## Continuità dei simboli

Per Bank of New York Mellon l'identificativo interno BK rimane fisso per non spostare la priorità alfabetica. I dati arrivano dal simbolo BK fino al 20 maggio 2026 e da BNY dal 21 maggio 2026, come da [comunicato ufficiale dell'11 maggio](https://www.bny.com/corporate/global/en/about-us/newsroom/press-release/bny-announces-planned-change-of-stock-ticker-symbol-to-bny-130465.html). La continuità è stata controllata rispetto a tutte le date del calendario prima di valutare i conti.
