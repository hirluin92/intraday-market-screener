# 36 ipotesi intraday su singolo strumento

Le tabelle descrivono il segnale di acquisto (+1). Per la vendita allo scoperto (−1) si invertono direzione e segno, scambiando massimi con minimi e ombre superiori con inferiori. Se entrambe le condizioni coincidono o nessuna è vera, il segnale vale zero. Le soglie sono fisse. Regole diverse possono produrre operazioni coincidenti.

## Convenzioni

- Una barra dura 30 minuti. Le ore di New York indicano quando il segnale è noto. In assenza di orario si verifica la condizione a ogni chiusura. Il motore considera solo il primo segnale utilizzabile per regola, strumento e seduta. Tra chiusura del segnale e apertura di ingresso trascorre un’intera barra.
- **O** è l’apertura odierna, **C** la chiusura della barra in esame, **P** la chiusura della seduta precedente. Il gap è O − P. Il corpo di una barra è la differenza tra la sua chiusura e la sua apertura. L’ampiezza è il massimo meno il minimo.
- **A** è la media semplice dei true range delle 20 sedute precedenti. Il true range misura la distanza tra il maggiore fra massimo e chiusura precedente e il minore fra minimo e chiusura precedente. Servono 21 sedute storiche. Una seduta abbreviata termina alla settima barra. Una barra mancante o invalida interrompe i segnali fino alla seduta successiva.
- **V** indica la mediana dei volumi della stessa mezz’ora nelle 20 sedute precedenti. **W** approssima il VWAP con la media, ponderata per i volumi, dei prezzi tipici (massimo + minimo + chiusura) / 3 dall’apertura alla barra corrente. Per i confronti storici alla stessa ora servono almeno 15 dati sui 20 possibili.

## 1. Direzionalità e reazioni intraday

| ID | Quando acquistare |
|---|---|
| `impulso30` | Alle 10:00, C − O ≥ 0,25 A. |
| `eccesso60` | Alle 10:30, O − C ≥ 0,50 A. |
| `persistenza90` | Alle 11:00, tre corpi positivi, chiusure crescenti e rialzo da O di almeno 0,30 A. |
| `inversione90` | Alle 11:00, recupero di almeno metà della perdita della prima ora, che era ≥ 0,35 A. |
| `deriva_mezzogiorno` | Alle 12:30, rialzo da O ≥ 0,40 A e ≥ 75% della somma degli spostamenti assoluti fra O e le sei chiusure successive. |
| `rientro_apertura` | Dopo una chiusura almeno 0,30 A sotto O, passaggio da una chiusura sotto O a una pari o superiore a O. |

## 2. Scarti tra sedute

| ID | Quando acquistare |
|---|---|
| `gap_spinta` | Alle 10:00, gap ≥ 0,25 A e C sopra O. |
| `gap_meta` | Alle 10:00, gap negativo di almeno 0,35 A e recupero di almeno metà del gap con C ancora sotto P. |
| `gap_chiuso` | Dopo un gap negativo di almeno 0,20 A, C raggiunge o supera P. |
| `gap_difeso` | Alle 10:30, gap ≥ 0,20 A, minimo dell’ora sopra il punto medio tra P e O e C sopra il massimo della prima barra. |
| `gap_esterno` | Alle 10:00, O sopra il massimo di ieri, minimo della barra su quel livello o più in basso e C di nuovo sopra il livello. |
| `gap_respinto` | Alle 10:00, O sotto il minimo di ieri e C strettamente dentro l’intervallo di ieri. |

## 3. Intervalli di apertura e livelli storici

| ID | Quando acquistare |
|---|---|
| `orb30` | Dopo le 10:00, C sopra il massimo della prima barra. |
| `orb60_stretto` | Dopo le 10:30, C sopra il massimo della prima ora, la cui ampiezza era ≤ 0,50 A. |
| `orb30_falso` | Dopo una chiusura sotto il minimo della prima barra, la chiusura immediatamente successiva è strettamente dentro l’intervallo iniziale. |
| `rottura_ieri` | O dentro l’intervallo di ieri, estremi inclusi, e C sopra il massimo di ieri. |
| `ombra_ieri` | O dentro l’intervallo di ieri, estremi inclusi. La barra scende sotto il minimo di ieri e chiude strettamente dentro l’intervallo, senza superare il massimo. |
| `canale20` | C sopra il massimo delle 20 sedute precedenti. |

## 4. Volume e prezzo ponderato

| ID | Quando acquistare |
|---|---|
| `volume_impulso` | Volume ≥ 2 V e corpo ≥ 0,15 A. |
| `volume_ombra` | Volume ≥ 2 V, ampiezza ≥ 0,20 A e ombra inferiore oltre metà dell’ampiezza. |
| `volume_ora` | Alle 10:30, volume dell’ora ≥ 1,5 volte la mediana storica della prima ora, C sopra O e nel quinto superiore dell’intervallo orario. |
| `vwap_recupero` | Chiusura precedente almeno 0,10 A sotto il W di allora, C sopra il W attuale. |
| `vwap_estremo` | C almeno 0,40 A sotto W con volume inferiore a V. |
| `vwap_test` | Le due chiusure precedenti superavano i rispettivi W. W sale rispetto alla barra precedente, il minimo attuale tocca o scende sotto W e C resta sopra W. |

## 5. Struttura delle sedute precedenti

| ID | Quando acquistare |
|---|---|
| `medie_rientro` | La media semplice delle ultime 5 chiusure giornaliere supera quella a 20, che sale. O sotto la media a 5 e C sopra. |
| `trend5` | Alle 10:00, guadagno netto di almeno A nelle cinque variazioni giornaliere precedenti e prima barra positiva. |
| `inversione3` | Alle 10:00, tre variazioni giornaliere consecutive negative e prima barra positiva. |
| `forza_ieri` | Alle 10:00, gap assoluto ≤ 0,10 A. Ieri corpo ≥ 0,50 A e chiusura nel decimo superiore della seduta. |
| `interna` | Ieri massimo inferiore e minimo superiore a quelli della seduta antecedente. C sopra il massimo di ieri. |
| `stretta7` | Ieri ampiezza strettamente minore che nelle sei sedute antecedenti. C − O ≥ 0,35 A. |

## 6. Configurazioni di barre, regimi e deviazioni alla stessa ora

| ID | Quando acquistare |
|---|---|
| `stretta4` | La barra precedente era più stretta di ciascuna delle tre che la precedevano. C supera il massimo della barra precedente. |
| `accelerazione` | Tre corpi positivi consecutivi di grandezza crescente, l’ultimo ≥ 0,15 A. |
| `alta_volatilita` | Alle 10:30, true range medio delle 5 sedute precedenti ≥ 1,30 A, perdita da O ≥ 0,25 A e seconda barra positiva. |
| `bassa_volatilita` | True range medio delle 5 sedute precedenti ≤ 0,80 A e C − P ≥ 0,30 A. |
| `inglobante` | La barra precedente era negativa e chiudeva almeno 0,25 A sotto O. La nuova barra apre al massimo alla chiusura precedente e chiude sopra l’apertura precedente. |
| `anomalia_oraria` | Il rendimento C/O − 1 è sotto la media storica alla stessa ora meno due deviazioni standard campionarie. Si richiede dispersione positiva. |

Il codice di riferimento è in `strategie.py`. Per ripetere i controlli locali su serie fittizie, eseguire `python test_strategie.py` dalla cartella dello studio.
