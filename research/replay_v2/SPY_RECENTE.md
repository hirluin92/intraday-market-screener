# Due archivi di SPY a un minuto per verificare il simulatore

Lo script legge due archivi pubblici di terze parti. Servono per prove tecniche a fonti separate. Non sono disponibili serie di bid e ask, documentazione completa delle rettifiche, unità di volume certificate o garanzie di equivalenza al feed consolidato SIP. I timestamps di apertura sono dedotti dalla griglia della sessione. Il solo calendario non certifica un prezzo.

## Uso

Con Python 3.11 e i pacchetti pandas, numpy, requests e pandas_market_calendars, eseguire il file nella cartella dello script. Per conservare gli archivi fuori dal repository, indicare un percorso esterno. Esempio per PowerShell su Windows

```powershell
python spy_recente.py --out "$HOME/dati_spy"
```

Con il checkout è possibile specificare anche `--reference` seguito dal percorso del CSV `research/datasets/spy_1d.csv`. Il programma confronta l'ultimo minuto della seduta con la chiusura giornaliera sulle date comuni. Non modifica i prezzi usando questa informazione futura. Non sono necessarie chiavi Alpaca né connessioni al broker.

Un archivio esistente viene riutilizzato solo se l'impronta SHA-256 corrisponde. Se una fonte cambia o richiede accesso, la procedura si ferma. Lo script crea o rigenera i file CSV e JSON omonimi nella directory di destinazione. Gli archivi dei fornitori rimangono locali e soggetti alle rispettive condizioni di uso.

## Riscontro del 29 dicembre 2026

| Fonte | Date incluse | Minuti validi | Sedute complete |
| --- | --- | ---: | ---: |
| [SPY2223](https://www.kaggle.com/datasets/charafovic/spy-intraday-data) | 30 settembre 2022 – 29 settembre 2023 | 97.526 | 250 su 251 |
| [SPY2426](https://www.kaggle.com/datasets/kaizhu256/spy-1min-ohlcv-over-2yr-2024-03-11-to-2026-03-13) | 11 marzo 2024 – 13 marzo 2026 | 195.480 | 504 su 504 |

Trattare separatamente i due periodi. Fra loro c'è un intervallo privo di osservazioni. Il 5 giugno 2023 mancano quattro minuti. Nessun minuto viene interpolato. Le otto giornate brevi sono complete. Per la seconda fonte si legge solo la tabella intraday, senza includere la copia alternativa o i campi giornalieri.

I CSV principali contengono timestamp di inizio minuto in UTC, symbol, open, high, low, close e volume. Il valore finale della barra diventa disponibile dopo la sua chiusura e l'eventuale latenza. I file con suffisso `-sessions.csv` riportano le lacune per seduta. I file `-quality.json` riportano le impronte delle fonti e dei CSV, gli anni, i controlli sulla griglia NYSE, le esclusioni e il confronto giornaliero facoltativo.

Lo scarto assoluto mediano rispetto al CSV giornaliero del progetto è di circa 0,02 USD per il primo campione e 0,04 USD per il secondo. Il 9 aprile 2025 si osserva lo scarto massimo di 5,25 USD. L'ultima barra e la chiusura ufficiale possono seguire regole differenti. La causa resta da verificare. Non attribuire un prezzo di chiusura garantito a un ordine del simulatore.

## Impronte SHA-256 degli ZIP verificati

- SPY2223 `6bb88bcaf4d987287ce24988ca63f1c25fc941456ed4d542667d64761ac2c369`
- SPY2426 `895af27824dac4be45ddddd5a2ed5da1a41515d774a8aaba986381babca7799e`
