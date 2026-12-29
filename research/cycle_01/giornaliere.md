# Ipotesi per la seduta successiva

Il catalogo è fissato prima del calcolo dei risultati. Le 26 ipotesi danno 2.272 combinazioni se sono presenti tutti i 94 strumenti. Ogni segnale riguarda soltanto lo strumento indicato. L'ingresso teorico all'apertura e l'uscita alla chiusura sono della stessa seduta. Una barra giornaliera non permette di ricostruire il percorso del prezzo o di verificare un'esecuzione in asta.

## Convenzioni

Il giorno di decisione è l'ultima seduta conclusa. Tutte le condizioni della tabella si riferiscono a quel momento. Il segnale positivo vale per la seduta immediatamente successiva nel calendario di borsa. Per la direzione negativa si scambiano rialzi e ribassi, soglie positive e negative, massimi e minimi, parte alta e bassa. Se mancano dati necessari non si genera un segnale. La disponibilità dei prezzi del giorno di esecuzione viene controllata separatamente dal simulatore.

Si usano prezzi e volumi rettificati per frazionamenti. **O, H, L, C** indicano apertura, massimo, minimo e chiusura. **P** è la chiusura precedente. **A** è la media su 20 sedute, escluso il giorno di decisione, di max(H, P) − min(L, P). **M** indica una media semplice delle chiusure. I rendimenti su più sedute si misurano da chiusura a chiusura. Le medie includono la seduta di decisione salvo diversa indicazione. Le deviazioni standard sono campionarie. Le classifiche non spezzano i pari merito a cavallo della soglia. Le condizioni sono scelte di ricerca senza stima dei parametri sul campione.

## 20 regole su ciascuno dei 94 strumenti

| ID | Condizione per acquistare all'apertura successiva |
|---|---|
| g_trend50 | C supera M50 e M50 è superiore a dieci sedute prima. |
| g_momentum_12_1 | La chiusura di 21 sedute fa supera quella di 252 sedute fa. Si esclude così l'ultimo mese circa. |
| g_canale20 | C supera il massimo delle 20 sedute precedenti. |
| g_spinta5 | C supera di almeno 1,5 A la chiusura di cinque sedute fa. |
| g_pullback | M20 supera M100 e C attraversa M20 dall'alto verso il basso. |
| g_rsi2 | C supera M200 e l'RSI a due sedute è inferiore a 10. Usiamo la quota percentuale dei rialzi nella somma delle variazioni assolute delle ultime due sedute, senza smussamento. |
| g_inversione3 | Le ultime tre variazioni della chiusura sono negative. |
| g_eccesso | Il rendimento di una seduta scende sotto la media delle 60 variazioni precedenti meno due deviazioni standard. |
| g_falsa_rottura | L scende sotto il minimo delle dieci sedute precedenti, poi C torna sopra quel livello. H non supera il massimo delle dieci sedute precedenti. |
| g_banda20 | C è inferiore a M20 meno due deviazioni standard delle ultime 20 chiusure. |
| g_gap_tiene | O supera P di almeno 0,35 A, L resta sopra P e C supera O. |
| g_gap_fallito | O è almeno 0,35 A sotto P e C supera P. |
| g_coda | L'ombra inferiore occupa almeno il 60% dell'intervallo H − L, ampio almeno 0,70 A. |
| g_espansione | H − L è almeno 1,5 A, C supera O e rientra nel quinto più alto dell'intervallo. |
| g_stretta7 | H − L è positivo e inferiore a ciascuno dei sei intervalli precedenti. C si trova nel terzo più alto. |
| g_interna | La seduta precedente è strettamente interna a quella ancora precedente. C supera il massimo della seduta interna. |
| g_volume | Volume almeno 1,5 volte la mediana delle 20 sedute precedenti e rialzo da O a C di almeno 0,30 A. |
| g_overnight | Sulle ultime 20 sedute il prodotto dei rapporti O/P supera 1 e il prodotto dei rapporti C/O è inferiore a 1. Si osserva lo scarto fra notte e giorno pur negoziando solo di giorno. |
| g_inerzia | In almeno 13 delle ultime 20 sedute C ha superato O. |
| g_settimana | Fra le ultime 12 sedute con lo stesso giorno della settimana della futura esecuzione, almeno otto hanno chiuso sopra l'apertura. Il calendario è noto in anticipo. |

## 6 confronti tra strumenti

| ID | Applicazione | Condizione di acquisto |
|---|---|---|
| g_divergenza_spy | 93 strumenti diversi da SPY | Lo strumento sale almeno dello 0,5% mentre SPY perde almeno lo 0,5% nella stessa seduta. |
| g_residuo_spy | 93 strumenti diversi da SPY | Il rendimento supera di oltre 1,5 deviazioni residue la previsione lineare sul contemporaneo rendimento di SPY. La regressione con intercetta usa le 60 variazioni precedenti e 58 gradi di libertà. |
| g_leader_settori | 11 ETF settoriali | Rendimento a 20 sedute positivo e fra i tre più alti degli undici ETF. |
| g_titolo_guida | 65 azioni | Rendimento a 20 sedute positivo e primo del gruppo di appartenenza. |
| g_ritardo_settore | 65 azioni | L'ETF associato guadagna almeno l'1% in cinque sedute e il titolo resta indietro di almeno due punti percentuali nello stesso periodo. |
| g_ampiezza_settore | 65 azioni | Il titolo scende nella seduta mentre almeno il 75% delle altre azioni del gruppo sale. |

Si usano i gruppi fissi di `gruppi.json`. Le graduatorie e il conteggio dei rialzi richiedono dati utilizzabili per ogni componente del gruppo. Gli abbinamenti sono di ricerca e rimangono invariati nel tempo.

| Gruppo | ETF | Gruppo | ETF |
|---|---|---|---|
| tecnologia | XLK | comunicazione | XLC |
| discrezionali | XLY | finanza | XLF |
| salute | XLV | energia | XLE |
| difensivi | XLP | industria | XLI |
| materiali | XLB | servizi_pubblici | XLU |
| immobiliare | XLRE | | |

Il campione di titoli sopravvissuti e le classificazioni attuali possono distorcere i confronti storici. Le variazioni non includono il reinvestimento dei dividendi. Alcuni segnali su gap o rendimenti possono quindi riflettere stacchi e altre operazioni sul capitale. Un segnale comune a più regole non rappresenta una conferma indipendente.
