# Prove offline per più titoli

I tre comandi lavorano su file locali. Non aprono il conto, non scaricano dati e non inviano ordini. Usare Python 3.11 o successivo e i pacchetti pandas, numpy e pandas-market-calendars. Dalla radice del progetto, tenere dati e risultati fuori dal repository, ad esempio in una cartella accanto al progetto. Scegliere una destinazione nuova per ogni prova.

## Preparare la cartella

Occorre un CSV a un minuto per titolo, con il nome del simbolo, ad esempio `SPY.csv`. Le colonne sono `timestamp,symbol,open,high,low,close,volume`. Le colonne aggiuntive sono ignorate. Gli orari in UTC con suffisso Z o +00:00 indicano l'inizio del minuto. Usare prezzi grezzi, una sola fonte per prova e la seduta regolare. Se si usa il [programma di acquisizione](ALPACA.md), suddividere il file combinato `1m.csv` per simbolo. Per le barre con inizio uguale all'ora di chiusura del mercato la seduta è già terminata.

## Confrontare cinque regole con la liquidità

```powershell
python -m research.replay_v2.panel --input ../storico/clean --output ../prove/titoli
```

Per impostazione predefinita il pannello considera SPY, AAPL, AMD, AMZN, NVDA e TSLA da gennaio 2020 a novembre 2026. Si possono indicare un sottoinsieme con `--symbols SPY,AMD` e un altro intervallo con `--start`, `--end` e `--skip-external`. La verifica esterna di SPY utilizza la regola positiva già fissata, dal 16 marzo 2026 in avanti. Si sovrappone al periodo finale e non si somma a quel risultato. Rispettare il [protocollo](PROTOCOLLO.md) ed evitare di ridefinire le regole dopo avere osservato la verifica finale.

Ogni simbolo ha un saldo autonomo per fase, regola e scenario. Il programma mantiene i prezzi storici anche prima dei frazionamenti. Una sola azione può costare più del tetto di spesa e impedire l'ingresso. Il gruppo di titoli scelto oggi non riproduce l'universo storico e il simulatore non gestisce un conto condiviso fra i simboli.

- In `holdout.csv`, `selected` è la scelta in base al secondo periodo. Può essere `cash`, che mantiene liquidità senza interessi. Il suo risultato è `selected_net`. La colonna `active` indica la migliore regola operativa nello stesso secondo periodo. Il suo netto nell'ultima fase è `net`. Leggere anche `stress_net`.
- Sulle stesse operazioni, il lordo `same_fills_gross` meno la penalità di prezzo `price_penalty` e le commissioni `fees` dà il netto. La simulazione `zero_net` azzera i costi fin dall'inizio e può cambiare quali operazioni passano i limiti.
- I registri dei movimenti, il controllo dei saldi e le esclusioni sono separati per titolo. La finestra richiesta va dalle 09.30 alle 11.15 comprese a New York. Escludere a posteriori le sedute con lacune in questa finestra può favorire quelle tranquille.

## Separare il ritardo dalla conferma

```powershell
python -m research.replay_v2.delay --input ../storico/clean --out ../prove/attesa
```

Le tre varianti usano gli stessi livelli calcolati sulla prima mezz'ora positiva. La prima tenta l'acquisto alle 10.01, la seconda alle 10.02. La terza tenta alle 10.02 solo se il minuto delle 10.00 chiude sopra il precedente. Aggiungere una conferma può evitare perdite o escludere profitti. Leggere insieme il numero di acquisti, il netto totale e il netto per acquisto in `variants.csv`. In `differences.csv` ogni differenza è calcolata come seconda variante meno prima. I giorni sono comuni ai titoli selezionati. Le differenze rispetto al pannello dipendono anche dal campione e dal saldo, che in questo caso prosegue per tutto il periodo. Gli intervalli a blocchi di cinque sedute sono esplorativi.

## Verificare due archivi di SPY

```powershell
python -m research.replay_v2.check_spy --archive ../dati_spy/SPY2426.csv --sip ../storico/clean/SPY.csv --out ../prove/fonti
```

Il confronto riguarda la finestra [SPY2426](SPY_RECENTE.md) e le barre della seduta regolare. `--daily` e `--post` accettano rispettivamente un CSV giornaliero con timestamp UTC e close, e uno con prezzi e volumi successivi alla chiusura per un controllo separato. `--volume-break YYYY-MM-DD` divide il confronto dei volumi in due periodi a scopo descrittivo. Un filtro di volume che cambia esito non è un'operazione dimostrata. I file riepilogano anche i prezzi discordanti e confrontano una regola solo sui prezzi a parità di giorni.

## Test locali

```powershell
python -m unittest discover -s research/replay_v2 -t .
```
