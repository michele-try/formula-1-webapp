# Regolamento della lega privata

Questa specifica descrive il gioco tra amici per il primo rilascio. Gli esempi sono inventati e servono come test di accettazione. Le proposte tecniche e i casi ancora da decidere sono indicati separatamente.

## Partecipazione e risultati

Il giocatore accede con il proprio account. Il nome mostrato deriva dal login. Solo gli iscritti alla lega possono partecipare e consultare la sua classifica e i suoi grafici. Il server ricava l'identità dall'account autenticato e verifica l'iscrizione anche sulle richieste dirette.

Ogni lega ha un gestore, chi l'ha creata, che da Il mio account accetta le richieste di ingresso e rimuove gli iscritti. È un ruolo distinto dal gestore dei Gran Premi, che chiude i voti e pubblica i risultati. Chi ha un account ma non è nella lega vede solo la pagina per chiedere di entrare. Chi viene rimosso esce da classifiche e statistiche; i suoi voti e punti restano salvati e tornano se viene riammesso. Il gestore della lega e il gestore dei Gran Premi non si possono rimuovere dal sito.

La lega aggrega classifiche e statistiche e non si iscrive alle stagioni: ogni utente decide per sé.

Ogni utente già iscritto ad almeno una lega può crearne altre da Il mio account, scegliendone il nome, e ne diventa il gestore. Il gestore può rinominarla. I nomi sono unici, senza distinguere maiuscole e minuscole. Per entrare in una lega la si cerca per nome o nell'elenco e si chiede di entrare; i suoi dati si vedono solo dopo l'accettazione. Ogni utente può far parte di 5 leghe al massimo, comprese quelle che gestisce. L'invito da parte del gestore è rimandato a dopo l'MVP.

Voti e iscrizioni alle stagioni sono separati per lega: chi fa parte di due leghe può fare scelte diverse in ciascuna. Calendario, scadenze e risultati ufficiali sono comuni. Il gestore dei Gran Premi li amministra dalla lega in cui ha quel ruolo; chi crea una lega non lo riceve.

Un utente può uscire da una lega: voti e punti restano salvati e tornano se il gestore lo accetta di nuovo. Il gestore della lega non può uscire, può solo eliminarla, anche con altri iscritti, riscrivendone il nome. L'eliminazione è definitiva e cancella iscrizioni, voti, punti e richieste di quella lega. Non può uscire chi gestisce i Gran Premi, e non si può eliminare la lega di cui fa parte o in cui sono stati pubblicati risultati ufficiali, che sono comuni a tutte.

Stagione, regole e lega si scelgono con gli stessi tre selettori in ogni pagina. Regole diverse da quelle della stagione ricalcolano i punti mostrati, anche nella pagina dei Gran Premi, e non cambiano quelli ufficiali.

Fino alla chiusura di ogni singolo pronostico solo il suo autore può leggerlo. Il server applica la regola anche a API, pannello amministrativo e statistiche. Dopo Q1 si possono vedere le pole degli amici, mentre i podi restano segreti fino al giro di formazione. A Monaco entrambe le scelte si svelano a Q1.

Ogni weekend prevede due pronostici.

| Pronostico | Scelta del giocatore | Risultato che fa fede |
|---|---|---|
| Pole | Un pilota | Miglior tempo valido in Q3 nelle qualifiche della gara lunga. Una penalità sulla griglia non cambia il vincitore del pronostico. La cancellazione di un tempo può cambiarlo. |
| Podio | P1, P2 e P3 in ordine. Vietato ripetere un pilota nel podio. Il poleman può comparirvi. | Classifica ufficiale della gara lunga dopo penalità e squalifiche, comprese le rettifiche successive. |

Sprint e qualifiche sprint sono escluse. Ogni giocatore può modificare il proprio pronostico nella finestra aperta. Vale l'ultima versione accettata dal server. Un invio respinto lascia intatta la versione precedente.

### Iscrizioni alle stagioni

L'accesso alla lega permette di consultare tutte le stagioni. L'iscrizione a una stagione aperta è volontaria e si effettua dal banner della stagione oppure da Il mio account. Solo gli iscritti attivi alla stagione possono inviare e modificare pronostici. Il gestore dei Gran Premi può amministrare e partecipare alle stagioni aperte ed è iscritto automaticamente; il gestore della lega si iscrive come gli altri.

Il ritiro blocca i nuovi invii e lascia intatte le revisioni precedenti, i punti e i dati pubblici. I voti espressi prima del ritiro diventano pubblici alla consueta scadenza. In classifica il giocatore ritirato compare come DNF in fondo alla tabella, senza posizione o medaglia. Le sue scelte restano nelle statistiche. La reiscrizione riattiva lo stesso record e la posizione viene calcolata sui punti ottenuti. Una stagione archiviata è conclusa e le iscrizioni sono congelate.

## Quando si gioca

| Pronostico | Apertura configurabile per weekend | Chiusura ordinaria | Chiusura a Monaco |
|---|---|---|---|
| Pole | Venerdì sera oppure giovedì | Inizio Q1 | Inizio Q1 |
| Podio | Giovedì oppure venerdì | Inizio del giro di formazione | Inizio Q1 |

A Monaco si presentano pole e podio insieme. Il salvataggio dei due pronostici avviene in un'unica operazione. Nel database restano due sessioni distinte. Configurare una finestra comune.

Il server accetta una richiesta se `apertura <= ora_server < chiusura`. Verifica il limite al salvataggio, anche se la pagina era stata aperta prima. Conservare gli istanti in UTC e mostrarli nel fuso del giocatore. Prima di pubblicare il weekend verificare che l'apertura preceda la chiusura anche in presenza di orari insoliti.

### Proposta operativa con API gratuite non in tempo reale

1. Importare in anticipo il calendario e far confermare all'amministratore le scadenze previste. Per il podio serve l'orario previsto del giro di formazione. Se manca, inserirlo manualmente. L'orario di arrivo dei dati non determina mai la chiusura.
2. Mostrare la scadenza prevista. Il server blocca le modifiche a quell'ora anche quando la fonte è irraggiungibile. Se viene annunciato un rinvio prima della chiusura, l'amministratore può aggiornare il limite, registrando ora, motivo e autore. A Monaco la modifica vale per entrambi i pronostici.
3. Se l'evento inizia prima del previsto, consentire la chiusura manuale immediata. Se l'anticipo emerge dopo, verificare l'ora effettiva e recuperare per ciascun giocatore l'ultima versione inviata prima del limite corretto. In assenza di versioni valide il pronostico risulta assente. Sospendere la pubblicazione dei punti fino alla verifica.
4. Se l'evento è in ritardo e il limite è già trascorso, mantenere il blocco in attesa di una decisione sulla riapertura. Una fonte differita da sola non garantisce la coincidenza tra blocco e inizio effettivo.
5. Importare i risultati dopo la sessione. Finché mancano dati affidabili mostrare «in attesa». Se la fonte fornisce solo la griglia, richiedere la verifica del Q3 all'amministratore. Pubblicare i punti quando il risultato è confermato.

## Punteggi

Una pole corretta vale **5 punti**. Sul podio ogni posizione esatta vale il proprio punteggio. Un pilota sul podio ma nella posizione sbagliata vale zero.

| P1 esatta | P2 esatta | P3 esatta | Podio interamente esatto | Pole e podio interamente esatti |
|---:|---:|---:|---:|---:|
| 2 | 3 | 4 | 15 totali per il podio | 25 totali per il weekend |

**Confermato dal foglio 2026** — I 15 e i 25 sono totali inclusivi. Il podio esatto vale 9 punti base più 6 di bonus. Se anche la pole è esatta si aggiungono 5 di bonus combinato. Per mantenere la granularità per sessione proponiamo di contabilizzare i due bonus sulla gara, con un massimo di 5 in qualifica e 20 in gara. Con la pole esatta e un podio parzialmente indovinato si sommano i punti delle singole posizioni ai 5 della pole.

### Regolamenti per stagione

| Regolamento | Pole | P1 | P2 | P3 | Bonus podio | Bonus weekend | Massimo weekend |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 5 | 4 | 2 | 1 | 3 | 5 | 20 |
| 2026 | 5 | 2 | 3 | 4 | 6 | 5 | 25 |
| 2027 | 5 | 2 | 3 | 4 | 6 | 0 | 20 + guadagni |
| 27bis | 5 | 2 | 3 | 4 | 6 | 0 | 20 + guadagni, massimo 10 per pilota |

Il regolamento originale di ciascuna stagione determina i punteggi ufficiali. La stagione 2027 usa il regolamento 2027. Nelle pagine Classifica, Statistiche e I miei piloti il selettore Regole permette di calcolare le stesse scelte e risultati pubblici con ciascun regolamento. Cambiando stagione si torna al suo regolamento predefinito. Il confronto non modifica i punti ufficiali. Per il 2025 il bonus podio si attribuisce con un punto per posizione; il bonus weekend conserva la suddivisione 2+1+1+1.

### Regolamento 2027

Deciso dal proprietario il 26 dicembre 2026, podio e bonus aggiornati il 27.

- **Bonus podio** — Il podio esatto vale 6 punti in più, anche con la pole sbagliata. Nelle statistiche per pilota si dividono in 2 per ogni posizione del podio. Non esiste un bonus per pole e podio insieme.
- **Guadagno** — Ogni pilota indovinato sul podio vale anche le posizioni guadagnate, senza massimo. Le posizioni perse valgono 0 e non tolgono punti. La pole non ha guadagno.
- **Penalità** — Se il pilota parte più indietro della sua posizione di qualifica, il guadagno si dimezza per difetto. Chi avanza in griglia per le penalità degli altri lo tiene intero.

$$g = \max(0,\ \text{griglia} - \text{arrivo}), \qquad g_{\text{pen}} = \left\lfloor g / 2 \right\rfloor \ \text{ se griglia} > \text{qualifica}$$

| Pilota indovinato | Qualifica | Griglia | Arrivo | Punti base | Guadagno | Totale |
|---|---:|---:|---:|---:|---:|---:|
| Antonelli | 4 | 4 | 2 | 3 | 2 | 5 |
| Penalizzato | 3 | 6 | 1 | 2 | 2 (5 dimezzato) | 4 |
| Avanzato per penalità altrui | 6 | 4 | 1 | 2 | 3 | 5 |
| Arretrato in gara | 1 | 1 | 3 | 4 | 0 | 4 |

Griglia e qualifica arrivano da Jolpica, o da OpenF1 prima della gara. La penalità non è dichiarata dalla fonte: si riconosce perché la griglia è peggiore della qualifica. Finché manca la griglia i guadagni valgono 0 e la pagina del GP lo segnala; scaricarla ricalcola i punti.

### Regolamento 27bis

Variante del 2027 da confrontare con il selettore Regole; non è ufficiale per nessuna stagione. Cambia solo il guadagno, che vale al massimo 10 posizioni per ogni pilota e non distingue le penalità.

$$g_{\text{27bis}} = \min\bigl(10,\ \max(0,\ \text{griglia} - \text{arrivo})\bigr)$$

Chi parte 15° dopo essersi qualificato 3° e vince ottiene 7 posizioni con il 2027 (14 dimezzato) e 10 con il 27bis.

### Compatibilità con il 2026

Per i GP ordinari prevedere invii indipendenti. Conservare i dati storici originali separatamente e segnalare i duplicati per verifica. Una scelta mancante riduce la partecipazione e rimane fuori dal denominatore della precisione per quella posizione. Per un podio con una o due posizioni compilate mostrare un avviso e consentire il salvataggio dopo conferma esplicita. Rifiutare sempre i piloti duplicati nel podio, anche sul server.

Nel foglio gli eventi senza risultati possono apparire a zero. Nel nuovo sistema mantenere separati assenza, attesa, annullamento e voto errato. Nessun orario di voto è ricavabile dalla sola data del GP.

### Weekend campione

Il pilota A ottiene il miglior tempo valido in Q3. Per una penalità arretra in griglia e B parte per primo. La pole del gioco resta A. L'ordine ufficiale d'arrivo è B, C, D, E.

| Giocatore | Pole scelta | Podio scelto | Qualifica | Gara | Totale |
|---|---|---|---:|---:|---:|
| Ada | A | B, C, D | 5 | 20 | 25 |
| Bruno | B | B, C, D | 0 | 15 | 15 |
| Carla | A | B, D, C | 5 | 2 | 7 |
| Diego | B | E, C, D | 0 | 7 | 7 |
| Elena | A | C, D, B | 5 | 0 | 5 |

**Rettifica di gara** — D viene squalificato. Il podio diventa B, C, E. Ada conserva la pole e centra P1 e P2, quindi ottiene 5 + 2 + 3 = 10. Bruno scende a 5. Rielaborare la stessa rettifica lascia invariati i totali.

**Rettifica di qualifica indipendente** — Ripartendo dal podio originale, il miglior tempo di A viene cancellato e B risulta il più veloce con un giro valido. Ada passa a 15 e Bruno a 25. Anche se cambia solo la qualifica, occorre ricalcolare il bonus registrato sulla gara.

### Altre prove di accettazione

| Scenario | Esito atteso |
|---|---|
| Apertura alle 18:00 e limite alle 15:00 del giorno dopo | Invio alle 18:00 accettato. Modifica alle 14:59:59 accettata. Alle 15:00 respinta. |
| A Monaco Q1 inizia alle 16:00 | Alle 15:59 un invio valido salva entrambe le scelte. Alle 16:00 anche la sola modifica del podio è respinta. |
| Giro previsto alle 15:00, rinvio alle 15:20 registrato alle 14:55 | Il server accetta alle 15:10 e respinge alle 15:20. |
| Limite previsto alle 15:00, inizio effettivo alle 14:58 verificato dopo la sessione | Secondo la procedura proposta, la modifica delle 14:59 perde validità e resta quella delle 14:54. |
| Risultato ancora assente, errore di pronostico, pronostico mancante | Grafici e classifica distinguono rispettivamente «in attesa», «errato» e «assente». Solo il secondo è un tentativo valutato ai fini della precisione. |
| Due amici dopo Q1 in un GP ordinario | Entrambi vedono le pole. Ciascuno vede solo il proprio podio. Un estraneo non può leggere dati tramite URL diretto. |

## Impatto sul modello dati

La [bozza iniziale](database_structure.md) descrive le tabelle di partenza. La granularità approvata per i punti è la singola sessione. I dettagli seguenti sono proposte per lo schema.

- **Lega e identità** — Tenere calendario, finestre e risultati sportivi condivisi. Collegare i giocatori alle leghe tramite iscrizioni univoche per lega e account. Associare pronostici, punti e accessi amministrativi all’iscrizione. Filtrare ogni aggregazione per lega e stagione. Vedi [schema ER](database_design.md).
- **Finestre e invii** — Per lega e sessione conservare apertura, evento di chiusura, limite previsto e limite effettivo verificato. Collegare entrambe le finestre di Monaco allo stesso evento di Q1. Conservare la cronologia delle scadenze e degli invii con l'ora del server, distinguendo primo invio e successive modifiche. Un solo pronostico valido per iscrizione e sessione.
- **Piloti e tempi** — Registrare gli iscritti alla sessione con pilota, squadra e numero. Collegare le scelte agli iscritti e impedire posizioni o piloti duplicati nello stesso pronostico. Conservare, quando disponibili, i singoli tempi sul giro in millisecondi, sessione, fase, pilota, numero di giro e validità. Una cancellazione deve lasciare una traccia. Per gli istogrammi conservare i campioni originali e gli istanti di invio, così si possono cambiare gli intervalli del grafico.
- **Risultati e punti** — Distinguere punti sportivi e punti del gioco. Salvare fonte, versione e stato del risultato. Mantenere un solo punteggio per iscrizione e sessione, con dettaglio dei bonus. A ogni rettifica sostituire in una transazione i punteggi interessati del weekend, compreso il bonus combinato. Ricavare i totali per weekend e stagione per somma. L'ultimo valore cumulato deve coincidere con la classifica.

## Decisioni del proprietario · 20 dicembre 2026

- **Sostituzione del pilota** — Il voto resta sul pilota scelto. Se la lista dei partecipanti cambia prima della chiusura, l'autore riceve un avviso. Il voto non passa automaticamente al nuovo titolare della vettura. Un pilota scelto che non partecipa non produce punti per quella posizione e nelle statistiche di precisione la posizione conta come errore.
- **Sessione senza esito** — Una qualifica senza Q3 valido o una gara annullata annulla solo quella sessione. La sessione annullata non dà punti e non entra nel calcolo della precisione. Il bonus del weekend perfetto non si assegna se manca una delle due sessioni.
- **Parità in classifica** — A pari punti i giocatori condividono il gradino più alto e il successivo viene saltato (1, 1, 3). Nessuno spareggio.

- **Annullamento prima della chiusura** — Il gestore può annullare una sessione in qualsiasi momento, anche con la votazione aperta o non ancora aperta (per esempio una gara cancellata in anticipo). Da quel momento la sessione non accetta nuovi voti né modifiche; le altre sessioni del weekend non cambiano. A Monaco, se il podio è annullato, la pole resta votabile fino a Q1 e il salvataggio congiunto vale per la sola pole (e viceversa). I voti già espressi restano segreti fino alla scadenza prevista. Il ripristino prima della scadenza riapre il voto della sessione; quello successivo richiede di pubblicare di nuovo il risultato.
- **Annulla sostituzione** — Una sostituzione o un ritiro inseriti per errore si possono annullare dal gestore finché la sessione non ha un risultato ufficiale. Il pilota originale torna a partecipare e il sostituto viene tolto. Se qualcuno ha già votato il sostituto, anche in un invio poi modificato, l'operazione è respinta e nessun voto va perso.

## Decisioni ancora da validare

1. Fissare orari e fuso delle aperture e gestione dei rinvii dopo il blocco. Confermare la procedura per gli anticipi e il salvataggio congiunto a Monaco.
2. Verificare su un weekend campione quali tempi, cancellazioni e rettifiche sono disponibili dalle fonti gratuite e quali richiedono conferma manuale.
