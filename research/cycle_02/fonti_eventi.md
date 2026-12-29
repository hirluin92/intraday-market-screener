# Come sono stati datati gli eventi societari

Rilevazione del 29 dicembre 2026 per le otto azioni in `minuti.json`. La finestra va dalla prima seduta del 2025 al 28 dicembre 2026 incluso, ora di New York. Ogni etichetta riguarda **una singola azione in una specifica seduta**. Per unire il registro alle prove di apertura servono insieme `symbol` e `data`.

## Risultati trimestrali

In `events/trimestrali.csv` ci sono 64 comunicazioni relative ai risultati, quattro per anno di pubblicazione per ciascuna azione. Corrispondono a 52 sedute distinte. I dati annuali che comprendono anche il quarto trimestre contano una volta sola. L'anno fiscale può differire dall'anno di pubblicazione.

| Azioni | Casi | Orari di accettazione osservati, ora di New York | Seduta assegnata |
|---|---:|---|---|
| BMY, GM, PNC, USB | 32 | dalle 06:32:00 alle 07:46:11 | Lo stesso giorno |
| F, GILD, MU, QCOM | 32 | dalle 16:00:55 alle 16:26:51 | Prima apertura successiva |

Ho confrontato le date indicate dagli emittenti con i rispettivi moduli 8-K depositati alla SEC. Per ciascuno dei 64 moduli ho verificato la voce 2.02 sui risultati e la presenza di allegati alla voce 99. Ho usato il campo **Accepted** di EDGAR per stabilire l'orario del deposito. Il [manuale SEC](https://www.sec.gov/files/edgar/filermanual/efmvol2.pdf#page=17) riporta gli orari operativi in Eastern Time.

- `pubblicazione` indica il giorno civile locale in cui è documentata la comunicazione. Per le trimestrali coincide con la data di accettazione del relativo 8-K. `fonte` rinvia alla scheda del deposito e `prova` ne specifica l'ora.
- L'accettazione del documento può seguire il primo lancio del comunicato. L'ora misura il deposito e non consente di ricostruire il momento esatto in cui ogni operatore ha ricevuto la notizia. Anche la telefonata con gli analisti può avvenire in seguito. Per esempio, GM ha [diffuso i risultati il 29 aprile 2025](https://investor.gm.com/static-files/14aea185-3e96-4975-89dc-b8dad1c210a2#page=4) e rinviato la telefonata al primo maggio.
- `data` è la prima seduta con apertura strettamente successiva all'orario documentato. Ho confrontato ogni istante con la chiusura precedente e l'apertura successiva di `calendario.csv`, convertendo gli orari in America/New_York. Tutte le sedute assegnate sono intere. La regola evita di attribuire al mattino una comunicazione dello stesso pomeriggio.

## Altri annunci

In `events/altre.csv` compaiono nove comunicazioni preapertura distribuite fra GM, MU, PNC, USB e GILD. Sei provengono dai comunicati originali diffusi dagli emittenti su PR Newswire o GlobeNewswire e riportano l'ora indicata dal distributore. Per gli altri tre ho incrociato gli annunci su BTIG e Arcellx con le registrazioni SEC delle società. Il campione è discrezionale, con operazioni societarie, aggiornamenti di previsioni, nomine e altri annunci. Non permette di stimare la frequenza o la redditività delle notizie in generale.

Una richiesta di prova a `get_news` di Alpaca sui simboli MU, QCOM, F, GM, PNC, USB, GILD e BMY dal 15 al 26 marzo 2025 ha restituito un elenco vuoto e nessun cursore successivo. Nello stesso intervallo è documentato il [comunicato di Micron del 20 marzo](https://www.globenewswire.com/news-release/2025/03/20/3046683/14450/en/micron-technology-inc-reports-results-for-the-second-quarter-of-fiscal-2025.html). Ho quindi escluso quel canale dalla raccolta. Una seduta priva di etichetta rimane una seduta senza evento censito.

## Come controllare le fonti

`events/fonti.csv` contiene le 73 coppie azione e seduta con i rispettivi collegamenti. La colonna `societa` rimanda al comunicato, alla pagina dei risultati o al calendario ufficiale dell'emittente. Per Ford alcune pagine indicano solo i dettagli della pubblicazione attesa o della conferenza. La colonna `riscontro`, quando valorizzata, fornisce un secondo riferimento societario o il lancio dell'agenzia. La colonna `deposito` contiene la registrazione SEC usata per l'orario, se applicabile. Questa tabella è un indice delle fonti delle altre due, quindi va esclusa dai conteggi di eventi.

Il registro serve a descrivere le condizioni in cui appaiono i segnali. Non misura la sorpresa rispetto alle stime degli analisti, il segno della notizia o il suo effetto causale sui prezzi. Più eventi possono cadere nella stessa seduta e i risultati possono risentire dello stesso movimento di mercato.
