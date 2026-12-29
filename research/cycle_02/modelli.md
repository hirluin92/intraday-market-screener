# Due filtri per i segnali di acquisto di g_overnight

Specifiche fissate prima del calcolo del ciclo 2. Le due domande sono se la relazione fra variabili e risultato netto sia abbastanza lineare da trasferirsi ad altre azioni e se le sedute passate più simili forniscano indicazioni su quelle future. Ogni modello produce una stima separata in USD per operazione. Si mantiene un segnale solo se la stima del modello in esame è strettamente positiva. Una previsione mancante non abilita l'ingresso. Non si scelgono soglie, parametri o variabili in base alle performance.

## Calendario e campioni

Si prendono le 65 azioni degli undici gruppi azionari di `gruppi.json` e soltanto le osservazioni con segnale di acquisto. Ogni riga titolo-seduta ha lo stesso peso. Si escludono ETF, indici e i 36 strumenti di `nuovi.json` da ogni stima di coefficienti, medie, scale o vicinato. Le 36 nuove azioni costituiscono l'unico universo delle previsioni, anche per il secondo periodo.

| Dati di addestramento sul calendario comune | Previsioni sui nuovi titoli |
|---|---|
| 2016–2022 | 2023–2024 |
| 2016–2024 | 2025–28 dicembre 2026 |

Il blocco di addestramento termina con l'ultima seduta dell'anno indicato. Il modello si stima una volta per periodo, senza aggiornamenti interni al periodo. La finestra dei prezzi per le variabili può iniziare prima del periodo di previsione. I dati sono giornalieri e rettificati per frazionamenti. Una riga con prezzi incoerenti, volume non positivo o valori mancanti è inutilizzabile. Si rispettano i buchi del calendario senza sostituzioni.

## Variabili e obiettivo

Per l'esecuzione alla seduta t, le variabili e la condizione di ingresso sono note alla chiusura di t−1. Si indichino con O, H, L, C e V i valori della seduta e con P la chiusura della seduta immediatamente precedente. I logaritmi sono naturali. Le finestre terminano a t−1 e richiedono tutte le osservazioni valide.

| Variabile | Definizione |
|---|---|
| notte20 | Somma di log(O/P) nelle ultime 20 sedute |
| giorno20 | Somma di log(C/O) nelle ultime 20 sedute |
| movimento5 | Logaritmo del rapporto fra le chiusure di t−1 e t−6 |
| ieri | Logaritmo di C/O in t−1 |
| volatilita20 | Deviazione standard campionaria di log(C/P) sulle ultime 20 sedute |
| ampiezza | Logaritmo di H/L in t−1 |
| volume_relativo | Logaritmo del rapporto fra V in t−1 e la mediana dei 20 volumi |

Il segnale di acquisto richiede notte20 > 0 e giorno20 < 0. Si calcola esclusivamente per l'addestramento il risultato netto teorico della seduta t su 1.000 USD frazionabili, pari a 1.000 × (C/O − 1) − 0,70 − 0,10 × (1 + C/O). Si richiedono variabili e risultato finiti nell'addestramento. Per le previsioni non si richiedono prezzi di esecuzione disponibili in t. La loro verifica è distinta e successiva.

## Come funzionano i filtri

Le variabili si centrano e si dividono per la deviazione standard della popolazione del solo campione di addestramento. Le colonne costanti hanno scala unitaria. Non si tagliano gli estremi. La regressione ridge minimizza l'errore quadratico medio più 0,10 volte la somma dei quadrati dei coefficienti, lasciando libera l'intercetta. Il secondo filtro prende la media aritmetica dei risultati netti delle 100 osservazioni di addestramento alla minore distanza euclidea sulle stesse sette variabili standardizzate. In caso di parità al limite si dà precedenza alla data anteriore e poi al simbolo in ordine alfabetico. Se ci sono meno di 100 osservazioni non si stima il filtro dei vicini.

Un vicino è una coppia titolo-seduta. Diversi vicini possono condividere il giorno o il titolo, quindi non sono 100 prove indipendenti. La diagnostica riporta la mediana dei numeri di date e simboli distinti fra i vicini. La scelta dei gruppi e dei titoli è retrospettiva. Anche la regola di partenza proviene da una ricerca precedente. Questi limiti restano nella valutazione temporale. Le discontinuità societarie e i dividendi possono inoltre influire sul confronto fra notte e giorno.

## Riproduzione

Eseguire `python -B -m unittest test_modelli` e poi `python modelli.py --root . --output esiti`. Il file `previsioni.csv` conserva tutte le coppie data-simbolo segnalate e le due stime. `diagnosi_modelli.csv` riporta per ciascuna finestra la composizione del campione, i parametri, le scale, i coefficienti sulle variabili standardizzate e la copertura dei vicini. Il programma non calcola la performance delle nuove azioni.
