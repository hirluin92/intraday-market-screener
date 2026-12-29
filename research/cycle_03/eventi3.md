# Trimestrali e direzione dei primi trenta minuti

Lo studio verifica se il movimento osservato nella prima mezz’ora prosegue o si inverte nelle ore successive. La prima mezz’ora è esclusa dal rendimento. L’analisi è esplorativa, su strumenti e periodi già osservati nel secondo ciclo. I risultati si riferiscono a barre storiche e prezzi teorici.

## Campione e orari

L’archivio privato contiene i dati per BMY, F, GILD, GM, MU, PNC, QCOM e USB dal 2 gennaio 2025 al 28 dicembre 2026. Si usano le 493 sedute intere di New York. Ogni data di trimestrale corrisponde alla prima apertura successiva all’accettazione del modulo 8-K presso la SEC. La data di accettazione può seguire il primo comunicato della società. Il registro del [secondo ciclo](../cycle_02/fonti_eventi.md) comprende 64 trimestrali in 52 giornate. Le nove ulteriori comunicazioni censite servono solo per escludere controlli. Altre notizie possono essere presenti anche in sedute senza etichetta.

Nella directory di input `eventi/` sono inclusi i registri `trimestrali.csv`, `altre.csv` e l’indice delle fonti `fonti.csv`. Le chiavi sono titolo e data della seduta. Il file `sedute.csv` contiene quattro prezzi e il numero di minuti disponibili nella prima mezz’ora. Deriva dalle barre SIP al minuto senza rettifiche del secondo ciclo. Per ripetere la riduzione dai file privati originali è disponibile la funzione facoltativa `estrai(origine, destinazione)` di `eventi3.py`. Il ricalcolo ordinario usa il solo pacchetto del terzo ciclo.

## Simulazione per singolo evento

- Alle 10.00 si confronta l’ultimo prezzo della barra iniziata alle 09.59 con il primo prezzo della barra iniziata alle 09.30. Occorrono tutti i 30 minuti. A parità di prezzo ci si astiene. Il movimento si misura in punti base come 10.000 volte il rendimento semplice.
- Il caso `segue` compra sui rialzi e vende allo scoperto sui ribassi. Il caso `inverte` fa il contrario. L’entrata usa l’apertura delle 10.01, dopo un intero minuto di attesa. L’uscita usa l’apertura delle 15.30. Nessuno stop. Se manca un prezzo, l’esito resta vuoto.
- Ogni segnale impegna 1.000 USD frazionabili. Il lordo è 1.000 volte la variazione percentuale espressa come frazione e moltiplicata per il segno della posizione. Il costo è 0,70 USD più 0,01% della somma degli importi di acquisto e vendita. Sotto stress sono 2 USD più 0,03% della stessa somma. Non sono stati verificati spread, fattibilità dell’esecuzione, vincoli e costi di prestito. Le simulazioni ribassiste sono solo diagnostiche.
- I totali dei segnali possono comprendere più posizioni simultanee. Per rimuovere i tre giorni migliori si sommano prima i risultati di ogni data all’interno di ciascun gruppo. Se restano meno di quattro giornate iniziali la statistica è omessa.

## Confronti storici

Per ogni evento, tra le 126 sedute intere **precedenti** disponibili a partire dal 2 gennaio 2025, si cercano cinque movimenti dello stesso titolo e dello stesso segno. Sono esclusi gli eventi censiti per quel titolo. Si ordina per distanza assoluta tra i rendimenti delle prime mezz’ore, dando priorità alla data più recente a parità di distanza. Le graduatorie usano i rapporti esatti tra decimali. I prezzi di entrata e di uscita si esaminano dopo la selezione, senza sostituire i casi con dati mancanti.

Si richiedono cinque confronti valutabili. Per ogni evento idoneo si calcola la media dei risultati dei controlli, usando lo stesso lato, gli stessi orari e gli stessi costi. Ogni evento ha lo stesso peso nella differenza media. I casi con meno controlli rimangono nel totale principale ma sono esclusi dal confronto appaiato. Un controllo può essere riutilizzato per più eventi. I cinque movimenti più simili possono essere lontani da quello osservato, soprattutto nei casi estremi. La differenza fra gruppi è descrittiva. Settore, regime di mercato, gap, intensità delle notizie e altri fattori possono contribuire allo scarto.

## Come leggere i risultati

Dalla directory del codice, eseguire `python eventi3.py --root "cartella_dati" --output "cartella_risultati"`. I file vengono scritti nella sottocartella `eventi/` della destinazione.

- `movimenti.csv` riporta una riga per trimestrale, la direzione e i controlli disponibili.
- `operazioni.csv` riporta il risultato di entrambe le ipotesi e, se possibile, il rispettivo confronto appaiato. Le due ipotesi sono alternative.
- `abbinamenti.csv` documenta le date selezionate e le distanze in punti base.
- `riepilogo.csv` distingue anno, ipotesi e verso della prima mezz’ora. `n` conta gli esiti misurabili e `successi` conta quelli con netto positivo. `media_appaiata` riguarda i soli eventi con cinque controlli, `controllo` la media dei controlli e `scarto` la loro differenza in dollari. `batte_controllo` conta i casi sopra la relativa media.
- `sensibilita.csv` aggiunge due verifiche scelte **dopo** aver esaminato la prima tabella. Per ogni gruppo separatamente, `primo_alfabeto` tiene una sola posizione al giorno, sul primo simbolo in ordine alfabetico tra quelli con segnale. La variante `cinque_entro_50pb` mantiene gli eventi con cinque controlli tutti distanti al massimo 0,50 punti percentuali dal movimento iniziale. Queste varianti servono a mostrare l’effetto delle sovrapposizioni e la qualità degli abbinamenti. Non rappresentano conferme indipendenti.
