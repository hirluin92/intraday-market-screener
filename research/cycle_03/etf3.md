# ETF · tre ipotesi esplorative del terzo ciclo

## Regole fissate prima del calcolo

Sono tre conti alternativi da 1.000 USD, solo in acquisto, senza reinvestimento. Si considerano le sedute intere di New York dal 2 gennaio 2020 al 28 dicembre 2026 inclusi. Le prime 60 servono a stimare le correlazioni. Si usano ETF come indicatori dei rispettivi mercati.

Alle 10.30 si calcola per ogni ETF il rendimento dalla prima apertura delle 9.30 all'ultima chiusura della barra 10.00–10.30, in percentuale. Si richiede SPY in rialzo di almeno lo 0,25%. Per ciascun candidato la correlazione di Pearson fra i suoi rendimenti della prima ora e quelli di SPY nelle 60 sedute intere precedenti deve essere almeno 0,40. Il valore di oggi resta fuori dalla correlazione. I rendimenti si confrontano arrotondati a dieci decimali in punti percentuali.

| ID | Selezione alle 10.30 | Condizione aggiuntiva |
|---|---|---|
| A | QQQ | Ritardo di almeno 0,25 punti percentuali su SPY |
| B | Primo per rendimento fra gli undici settori ammessi dalla correlazione | Vantaggio di almeno 0,25 punti su SPY |
| C | Ultimo per rendimento fra gli undici settori ammessi dalla correlazione | Ritardo di almeno 0,25 punti su SPY |

I settori sono XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, XLV e XLY. Vince il primo simbolo in ordine alfabetico in caso di parità. Se nessuno è ammesso, si resta in liquidità. Le regole A e C ipotizzano un recupero, la B una prosecuzione. Una differenza relativa alle 10.30 può persistere o accentuarsi. L'operazione non include una copertura su SPY.

Ogni conto apre al massimo una posizione per giorno all'apertura della barra delle 11.00 e la chiude all'apertura della barra delle 15.30. Le due barre danno prezzi teorici. Il criterio non richiede informazioni successive alle 10.30. Costo base di 0,70 USD più lo 0,01% di ogni controvalore scambiato. Con costi maggiorati si applicano 2 USD e lo 0,03% per lato. Si escludono finanziamento, imposte e cambio. L'esposizione frazionaria, il ritardo, la liquidità e gli spread reali possono differire.

## Confronti fissati in anticipo

Si distinguono 2020–22, 2023–24, 2025, 2026 e 2025–26. Si misurano il numero di operazioni e di utili al netto, il risultato netto, quello con costi maggiorati e il saldo a costo base privato dei tre giorni migliori. Se ci sono meno di quattro operazioni, il saldo privato dei tre giorni migliori non viene esposto. I periodi si sovrappongono e non vanno sommati.

1. SPY agli stessi orari e nelle stesse sedute, con lo stesso capitale e gli stessi costi.
2. Media netta per operazione degli stessi ETF nelle sedute in cui la regola non compra nulla, negli stessi orari del periodo e dopo le prime 60 sedute. Si ponderano le medie per simbolo con le frequenze dei simboli selezionati dalla regola in quel periodo. Confronto retrospettivo descrittivo, senza selezione anticipata dei pesi.
3. Per B e C, la media netta di un singolo acquisto scelto a caso con probabilità uniforme fra i settori ammessi dalla correlazione alle 10.30 negli stessi giorni. Si calcola direttamente la media teorica, senza sorteggi. È un confronto a parità di giornata per distinguere la scelta del settore dall'effetto del mercato.

Si conservano anche i risultati del controllo più severo con costi alti ed esclusione delle tre date migliori secondo quel costo. I dati del 2025–26 sono già noti dagli altri studi. Le regole sono fissate prima di questa elaborazione, ma la scelta di indicatori e soglie può risentire degli studi precedenti. Nessuna deduzione di significatività o operatività da questi tre confronti.

## Uso e struttura

I quattro prezzi del file privato `etf/prezzi.csv` provengono dalle barre Alpaca SIP a 30 minuti con rettifica dei frazionamenti del primo ciclo. Per ogni ETF e seduta intera si conservano l'apertura della barra delle 9.30, la chiusura della barra delle 10.00, le aperture delle barre delle 11.00 e delle 15.30. Le due ultime colonne sono destinate solo al calcolo del risultato economico. Sono presenti 1.742 sedute intere per ciascuno dei 13 ETF, senza lacune nei campi utilizzati. Sono importi per quota su base rettificata. Il rapporto fra due prezzi dello stesso giorno elimina il fattore comune di rettifica, salvo arrotondamenti.

Dalla directory del codice, eseguire il modulo indicando la directory che contiene la sottocartella etf e la radice dei risultati.

```bash
python etf3.py --root "percorso/dati" --output "percorso/risultati"
python -W error -m unittest -v test_etf3
```

- `etf/registro.csv` conserva una riga per giorno e conto dopo la finestra iniziale. Il simbolo candidato può comparire anche nei giorni in cui il conto resta fermo. Si identificano le operazioni tramite il campo `segnale`. I rendimenti della prima ora sono percentuali, lo scarto è in punti percentuali, gli importi in USD. Le colonne spy e settori contengono i risultati netti dei confronti della stessa data.
- `etf/riepilogo.csv` contiene le somme e le medie per conto e periodo. Le differenze sottraggono il saldo del confronto da quello del conto. Il numero di giorni senza segnale è specifico per conto. I valori vuoti indicano controlli non applicabili o non calcolabili.

La funzione facoltativa `estrai(origine, root)` rigenera i quattro prezzi a partire dalla cartella privata del primo ciclo contenente calendario.csv e chunks. Per ripetere il terzo ciclo basta il file ridotto consegnato, senza collegarsi a un servizio esterno.
