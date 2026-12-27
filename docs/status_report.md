# Formula 1 tra amici · Stato del progetto

## 27 dicembre 2026 · Pull request, test automatici e aggiornamento del server

**Flusso.** Si lavora su un branch, la pull request verso `main` lancia i test su GitHub Actions e il merge pubblica. Istruzioni nel [README](../README.md).

**Perché è il server a cercare le novità.** Un timer controlla `main` ogni due minuti. L'alternativa, GitHub che entra nel server via SSH, richiederebbe di affidare a GitHub una chiave con pieni poteri. In cambio l'aggiornamento arriva con un piccolo ritardo.

**Se va male.** Il server torna al codice di prima quando la pagina di accesso non risponde, e non ritenta la stessa versione. Non riporta indietro il database, per non perdere voti arrivati nel frattempo. Provati sul server un guasto simulato e un aggiornamento riuscito.

**27bis fuori da `main`.** Il regolamento sperimentale vive nel branch locale `feature/regole-27bis`. La migrazione 0013 resta perché è già applicata sul server; la 0014 toglie il codice dalle scelte senza toccare dati.

**`utils/`.** Raccoglie gli script manuali sui database, compreso il download dal server. In `rule_exploration.py` il terzo posto 2027 vale 4, come nel gioco.

**Aperto.** GitHub non impedisce ancora il merge con i test rossi: va attivata la protezione di `main`. I job per risultati, piloti e calendario restano un [piano](how_to_control_the_database.md#9-piano-dei-job-automatici).

## 27 dicembre 2026 · Sito sul server Hetzner

**Perché.** Il sito resta acceso senza il PC del proprietario e le scadenze dei voti seguono un orologio sincronizzato. Server CPX02 a Helsinki (1 GB di RAM), scelto dal proprietario. SQLite resta il database: il gruppo è piccolo e gira un solo server.

**Come.** Il servizio di sistema `f1` avvia lo stesso `scripts/run_tunnel.py` con il dominio fisso. L'unica porta aperta è SSH, solo con chiave. L'utente del sito non ha privilegi e può scrivere solo nella cartella dei dati. Istruzioni nel [README](../README.md).

**Provato.** Copia del database identica e integra, pagine autenticate su un backup ripristinato, aggiornamento, ripartenza dopo la caduta del tunnel e dopo il riavvio del server.

**Aperto.** I backup giornalieri stanno sullo stesso server, oltre a quelli di Hetzner: manca una copia automatica altrove. Nessun avviso se il sito si ferma.

## 27 dicembre 2026 · Regole 2027 aggiornate, 27bis e migliori punteggi

**Regole.** Il 2027 vale 2/3/4 sul podio con 6 punti di bonus, senza massimo ai guadagni. Il 27bis (dal 27 dicembre in un branch separato) è identico, con guadagno fino a 10 per pilota e nessun dimezzamento per le penalità. È selezionabile in ogni pagina e non è ufficiale per nessuna stagione. Formule nel [regolamento](game_rules.md).

**Bonus podio per pilota.** Nelle statistiche i 6 punti si dividono in 2 per ciascun pilota del podio, come nel 2026 (scelta del proprietario). Il poleman non riceve più una quota. I totali dei giocatori non cambiano.

**Migliori punteggi.** In Classifica un riquadro a lato elenca i punteggi più alti in un singolo GP della stagione, secondo le regole selezionate, con tante righe quanti sono i giocatori in classifica.

**Migrazione 0013.** Aggiunge il codice 27bis ai regolamenti ammessi. Non tocca voti e punti.

## 26 dicembre 2026 · Regolamento 2027

**Regole.** Pole 5, podio 2/3/5, podio esatto +5 anche con la pole sbagliata, nessun bonus weekend. Ogni pilota indovinato sul podio vale anche le posizioni guadagnate, dimezzate per difetto se è partito più indietro della qualifica. Testo ed esempi nel [regolamento](game_rules.md). Il proprietario ha scelto quando assegnare il bonus podio, il dimezzamento solo per chi arretra e lo zero per le posizioni perse. È il regolamento ufficiale della stagione 2027; negli altri anni si confronta dal selettore Regole.

**Perché serve la qualifica.** Le fonti non dichiarano le penalità in modo utilizzabile. Griglia peggiore della qualifica le individua, pit lane compresa. La migrazione 0012 conserva la posizione di qualifica accanto a quella di griglia e il guadagno accanto agli altri punti, così un totale si può sempre scomporre.

**Dipendenza nuova.** Nel 2027 i punti della gara dipendono dalla griglia. Se il risultato è pubblicato prima, i guadagni valgono 0 e la pagina lo segnala; «Scarica griglia» ricalcola i punti. Conviene riscaricarla a gara finita, per le correzioni della fonte.

## 26 dicembre 2026 · Griglia di partenza

**Pagina GP.** Sopra «Pronostici della lega», in una scheda con lo stile di quella del podio (scelta del proprietario), due file sfasate con posizione, colore squadra e sigla. Compare alla chiusura della pole; finché mancano i dati mostra «Griglia in attesa». Dal regolamento 2027 determina i guadagni.

**Fonti.** Jolpica, che comprende le correzioni finali; prima della gara OpenF1. Ada usa «Scarica griglia» in Gestione GP e lo ripete dopo una penalità o a gara finita. Il GP si abbina per data, mai per numero di round, perché i calendari differiscono.

**Database.** La migrazione 0011 aggiunge solo la tabella `GridPosition`. Installata sul gruppo con backup; 7.242 righe esistenti invariate. Caricate 45 griglie, 24 del 2025 e 21 del 2026, con `griglia --anno 2025 2026`.

**Verifica.** Backend, Frontend e QA effettivamente avviati. Griglie uguali alla fonte, 402 test e 12 test Chromium OK. Dopo il QA il Lead ha aggiunto un tetto di 20 secondi allo scaricamento e il rifiuto delle griglie con meno di metà dei partecipanti.

**Bahrain 2026.** Il proprietario conferma che si è corso a Kuala Lumpur: data corretta al 4 ottobre, con backup, e griglia caricata. Le griglie sono ora 46. Le scadenze di voto importate restano quelle di aprile.

**Aperto:** Abu Dhabi 2026 resta annullato e senza griglia per scelta del proprietario, perché mancano i pronostici del gruppo. Lo scaricamento tra qualifica e gara non è ancora provato su un weekend in corso.

## 26 dicembre 2026 · Previsto e reale, assi da zero e menu dei piloti

**Barre.** Nei due grafici assi e curve partono da (0,0): l'altezza della barra si legge sull'asse y e il numero in cima non serve più. Il punto (0,0) è solo disegno. Il proprietario ha confermato la scelta; con `ORIGIN = false` in `game/static/game/positions.js` torna l'aspetto precedente.

**Barra del gruppo.** Nel secondo grafico deve essere la distanza dalla posizione vera, non dalla previsione del titolare. Il calcolo era già questo e non è cambiato; ora un test distingue le due definizioni.

**Menu.** Solo piloti arrivati a podio o messi a podio da almeno un giocatore, con lo stesso menu dei Gran Premi: colore, cognome e sigla.

**Verifica.** Data Science, Frontend e QA effettivamente avviati. Ricalcolo indipendente su una copia del gruppo, 3.200 punti senza differenze. Django check, 371 test e 9 test Chromium OK.

**Aperto:** se manca il valore in x = 1, la curva ci passa sopra e può sembrare un dato. Telefono reale non provato.

## 24 dicembre 2026 · Previsto e reale, uscita ed eliminazione delle leghe

**Previsto e reale.** In Statistiche due grafici per il pilota scelto dal menu: dove lo si era messo per ogni posizione vera, e dove è arrivato per ogni previsione. Il proprietario ha approvato formule, gruppo senza il titolare e statistica «Esatte». Definizioni in [analytics](analytics.md). Un ricalcolo separato sui dati del gruppo ha confrontato 5.616 punti senza differenze.

**Distanza media.** Su richiesta del proprietario, barre dietro le curve con il valore in cima, senza secondo asse: mostrano l'errore assoluto medio, che la media delle posizioni nasconde quando errori opposti si compensano.

**Leghe.** Tutta la gestione è nel menu a scomparsa «Gestione leghe» di Il mio account. Si può uscire da una lega conservando voti e punti; il gestore può eliminarla riscrivendone il nome. La lega che contiene il gestore dei Gran Premi non si può eliminare, perché i risultati ufficiali sono comuni. Nessuna migrazione.

Leghe realizzate dall'agente Backend, grafici dal Lead.

**Aperto:** una richiesta di ingresso non si può ritirare e una lega non si può cedere. Chi resta senza leghe non può crearne una, solo chiedere di entrare. Concorrenza provata solo su SQLite.

## 24 dicembre 2026 · Più leghe e tre selettori comuni

**Leghe.** Ogni utente già in una lega può crearne altre da Il mio account, cercarne una per nome o nell'elenco e chiedere di entrare. Il gestore può rinominarla. Massimo 5 leghe per utente. Il proprietario ha scelto voti e iscrizioni alle stagioni separati per lega, quindi lo schema non cambia: `Membership` lega già ogni pronostico alla lega. Calendario e risultati restano comuni e li amministra ada da «Tra amici». L'invito da parte del gestore è rimandato a dopo l'MVP.

**Selettori.** Stagione, regole e lega compaiono in ogni pagina, nello stesso ordine e nella stessa posizione. La lega scelta resta nella sessione. Ogni modulo dichiara la propria lega, così un voto inviato da una scheda aperta su un'altra lega non finisce in quella sbagliata.

**Regole nei Gran Premi.** Con regole diverse da quelle della stagione i punti della pagina si ricalcolano in lettura con lo stesso servizio dei punti ufficiali, che non cambiano. Su una copia del gruppo la somma di tutti i GP coincide con la classifica per 2025 e 2026 con entrambi i regolamenti (647, 666, 734 e 775 punti).

Backend e QA indipendente effettivamente avviati; barra dei selettori e pagina GP realizzate dal Lead. Corretto anche il test nel browser sul cambio delle regole, che agiva prima del caricamento della pagina.

**Aperto:** concorrenza provata solo su SQLite. `game/browser.py` fallisce perché cerca la sigla del pilota al posto del cognome, già prima di queste modifiche.

## 24 dicembre 2026 · Gestore della lega, regole per stagione e potenziale per scelta

**Lega.** Il gestore (`League.owner`, chi crea la lega) accetta e rimuove gli iscritti da Il mio account → Gestione della lega. Nella lega attuale è michele. Il ruolo è separato da quello di ada, che continua a chiudere i voti e pubblicare i risultati. Accettare un utente non lo iscrive ad alcuna stagione. Il proprietario ha scelto di non aprire una registrazione pubblica: gli account si creano da terminale, con `aggiungi --in-attesa` se devono chiedere di entrare. Un account fuori dalla lega vede solo la pagina di richiesta. Chi viene rimosso esce anche da classifiche e statistiche storiche; voti e punti restano nel database e tornano con la riammissione.

**Regole.** «Come si gioca» e i punti accanto alle posizioni seguono il regolamento predefinito della stagione mostrata.

**Istogramma del potenziale.** Modalità Totali, Per scelta e Tick. La formula approvata dal proprietario è in [analytics.md](analytics.md).

Backend, Data Science e QA indipendente effettivamente avviati. Il QA ha ricalcolato il grafico in 200 casi senza differenze e ha trovato un difetto lieve, corretto dal Lead (pagina vuota se la sessione scade durante un'azione sulla lega). Il Lead ha provato migrazione e pagine a 375 e 1340 px su una copia del gruppo.

**Aperto:** richieste davvero simultanee e PostgreSQL non provati. Il test `test_scoring_rules_navigation_on_mobile_and_desktop` di `browser_season` fallisce anche sul codice precedente. Nelle stagioni storiche «Chiuso il» appare senza data, con un errore JavaScript già presente.

## 23 dicembre 2026 · Menu piloti, confronto e chiusura di prova

Il menu dei piloti mostra colore della squadra e cognome in grassetto, nella scelta e nell'elenco. È tornato attivo anche in `compile_test`, dove dal 21 dicembre si usavano i menu nativi perché sul dispositivo del proprietario l'elenco non si apriva. La causa di allora non è stata trovata: va riprovato su quel dispositivo.

Nel confronto della precisione la propria barra resta rossa e quella dell'avversario è sempre blu tratteggiata. Gli altri grafici mantengono i colori personali dei giocatori.

`schedule_close` imposta la scadenza a un minuto e lascia che la votazione si chiuda da sola, come in un GP vero. Il Lead l'ha limitata alle stagioni di prova, perché in una vera sostituirebbe l'orario previsto. Il reset riporta queste finestre alla chiusura manuale. Provata in Chromium su una copia del gruppo, senza modificare il database originale.

Il QA indipendente ha verificato permessi, segretezza, finestra congiunta e reset. Corretti dal Lead: l'etichetta «Q1» fuorviante nelle stagioni di prova e la programmazione di una sessione annullata. I due fallimenti intermittenti di `test_scenarios_a2` sono spiegati: arretrando l'orologio di 2 secondi si ottengono gli stessi errori. Quei test ora non dipendono dall'orologio del PC.

## 23 dicembre 2026 · Riapertura automatica del tunnel

Se il link non diventa raggiungibile entro 90 secondi, `scripts/run_tunnel.py` ferma tunnel e server, attende un secondo e apre un tunnel nuovo. Un link già verificato non viene mai sostituito. Su decisione del proprietario lo script si ferma dopo tre tentativi falliti. Con HTTP 429 si ferma subito e mostra l'ora dopo cui riprovare, letta da `Retry-After`. Il tempo di prova supera i 60 secondi per cui i resolver ricordano un nome non ancora pubblicato.

Il QA indipendente ha trovato due casi in cui Ctrl+C poteva lasciare processi accesi e altri difetti minori, corretti dal Lead. Prova con 22 arresti su processi veri (cloudflared e server finti): nessun orfano. Django check superato. La suite, divisa in quattro gruppi, ha superato 292 test su 293. Il fallimento, `test_idempotent_and_restore`, non riguarda il tunnel: dipende dall'orologio del PC che torna indietro, come riprodotto in seguito.

**Aperto:** nei sette tunnel reali di collaudo il link non è mai stato raggiungibile. In quello esaminato nel dettaglio Cloudflare confermava la connessione, ma il nome non esisteva nel DNS. Poi Cloudflare ha risposto HTTP 429. Un tunnel nominato con dominio proprio resta la soluzione da valutare.

## 23 dicembre 2026 · Guida al database e piano dei job

La [guida](how_to_control_the_database.md) spiega come aggiungere un GP, pubblicare e rettificare risultati, scrivere aggregazioni e leggere le query delle statistiche. Il Lead ha eseguito i blocchi Python in ordine su una copia del database del gruppo; nessun codice applicativo è cambiato e la suite di test non è stata rieseguita. Nessuno specialista avviato.

Apertura e chiusura dei voti sono già un confronto con l'ora del server e non richiedono job. Per risultati, piloti, calendario e backup il Lead propone comandi Django lanciati da un timer di sistema, senza Celery. Jolpica riproduce tutte le 88 posizioni dei 22 GP 2026 con risultato; OpenF1 è stato provato su Las Vegas e Qatar. Il numero del round differisce tra le fonti e il nostro calendario, quindi l'abbinamento va fatto per data e ora. Restano da decidere automatismo o conferma, rettifiche tardive, canale degli avvisi e server.

## 23 dicembre 2026 · Iscrizioni volontarie per stagione

Aggiunta `SeasonMembership` con vincolo univoco sul membro della lega e la stagione. Un'iscrizione attiva consente il voto, il ritiro cambia lo stato mantenendo i pronostici, revisioni e punteggi. La reiscrizione riattiva lo stesso record. Il gestore è iscritto automaticamente alle stagioni aperte e può amministrarle. Il banner delle pagine stagionali e la sezione iscrizioni del profilo si appoggiano a POST autenticati con protezione CSRF. Le stagioni archiviate non consentono modifiche alle iscrizioni.

La classifica mostra i ritirati in fondo come DNF, senza posizione o medaglia anche ordinando le colonne. I loro voti e punti pubblici continuano a entrare nelle statistiche, con la segretezza delle sessioni ancora aperte. Gli utenti mai iscritti consultano i dati di gruppo e non sono conteggiati come giocatori della stagione. La decisione del Lead è consentire la reiscrizione con recupero della posizione basata sui punti già ottenuti.

Migrazione 0009 verificata su copia di collaudo e applicata al database del gruppo dopo un backup SQLite privato. Verificata l'integrità e la conservazione di tutte le righe originali. Nel 2027 e in compile_test è iscritto solo il gestore. Lo storico 2025 conserva sei giocatori e 647 punti originali, il 2026 nove giocatori e 775 punti originali. Il Lead ha provato iscrizione, ritiro e reiscrizione su copia del gruppo.

Backend, Data Science e Frontend effettivamente avviati in parallelo. QA indipendente ha poi verificato tre scenari end-to-end con CSRF, isolamento tra le stagioni, accesso illegittimo, ritiro con pronostico segreto e rientro. Test mirati backend 26, analytics 44, frontend 18 e 8, QA 3, scenari Lead 125 superati. Resta da collaudare un browser reale; PostgreSQL concorrente non provato.

La nuova [guida al serving Django](how_django_serves.md) segue il comando locale del proprietario, descrive il ciclo `socketserver.BaseServer.serve_forever()`, i thread, autoreload, il protocollo WSGI, middleware, URL, ORM e risposta HTML. Verificata l'implementazione reale Django 5.2.20 e Python 3.13 installata nel progetto.

Controlli finali del Lead superati: `manage.py check`, `makemigrations --check --dry-run` e suite completa su database SQLite isolato con `manage.py test --parallel 4 --noinput`, 286 test OK. Una fixture di visualizzazione preesistente è stata aggiornata iscrivendo il giocatore esplicitamente, coerentemente con il nuovo requisito.

## 23 dicembre 2026 · Storico 2025 e regolamenti a confronto

Il foglio 2025 è stato importato in `gruppo.sqlite3` con la stagione archiviata e gli account esistenti. Il comando `unisci_storico_2025` verifica il regolamento, le corrispondenze tra i fogli e ogni punteggio per GP in una transazione. La copia di sicurezza privata del database precedente è in `.local/`. Importati 24 GP, 48 sessioni, 6 giocatori, 285 pronostici e 570 scelte. Tutti i 144 punteggi per GP coincidono. Integrità SQLite e chiavi esterne verificate; tutte le righe preesistenti preservate integralmente.

La migrazione 0008 aggiunge il regolamento predefinito per stagione. Il 2025 vale 5/4/2/1, bonus podio 3 e weekend 5; il 2026 vale 5/2/3/4, bonus 6 e 5. Il 2027 e le stagioni di prova conservano il regolamento 2026. Si è scelto di ricalcolare i confronti in lettura usando il servizio di calcolo comune, evitando copie dei punteggi ufficiali. Il selettore accanto alla stagione nelle tre pagine di report permette entrambi i regolamenti; al cambio stagione riparte dal predefinito. Il 2025 ha 647 punti originali e 666 con le regole 2026; il 2026 mantiene 775 punti originali e raggiunge 734 con le regole 2025. I totali dei piloti coincidono con quelli dei giocatori in tutte le combinazioni. I tre iscritti assenti nel 2025 non compaiono nella classifica, nelle medie o nei grafici personali.

Risultati e voti derivano dal foglio, le formazioni per GP dalla griglia iniziale F1 e dai cambi di Suzuka e Imola (fonti pubbliche [griglia 2025](https://www.formula1.com/en/latest/article/2025-f1-grid-all-the-driver-and-team-line-ups-confirmed-so-far.7yijhWBNHjqKwHTRFEMZUa), [Tsunoda/Lawson](https://www.formula1.com/es-ES/latest/article/breaking-tsunoda-to-replace-lawson-at-red-bull-from-japanese-gp-as-new.49qawI5Q4YYPhhMJpHqUiO), [Colapinto](https://www.formula1.com/en/latest/article/alpine-confirm-colapinto-to-replace-doohan-for-next-five-rounds-as-team-opt-to-rotate-seat.4lH96VnGHyC45S3yjeJOMK)). Non sono stati ricostruiti i singoli ritiri o gli orari delle sessioni storiche; il foglio non contiene orari di voto, quindi il grafico degli anticipi rimane senza dati.

Backend, Data Science e Frontend effettivamente avviati in parallelo; QA indipendente avviato dopo il backend. Prove mirate backend 9, analytics 43, QA 2; Django check, nessuna migrazione mancante e suite isolata di 277 test superati. Il Lead ha verificato su copia privata tutti i report con entrambi i regolamenti, anche per un account assente nel 2025.

Frontend ha inoltre superato 47 test mirati e i 4 test di navigazione (incluso il nuovo test aggiunto dopo la suite completa). Il collaudo Chromium aggiunto è bloccato dai permessi sui socket locali e dal timeout dell'approvazione automatica. Sul database finale verificata l'assenza dei tre non partecipanti in entrambi i regolamenti.

## 22 dicembre 2026 · Gestione utenti da riga di comando

`utils/run_read_database.py` offre i comandi `read_database`, `list_users` e `recover_user_password`. Il proprietario voleva stampare nome utente e password. Il database conserva solo l'hash, quindi lo script confronta con l'hash le password del file credenziali locale e mostra soltanto quelle ancora valide. Per gli altri utenti `--reset` genera una nuova password tramite il comando esistente `giocatori reimposta`. Le password non vengono salvate in chiaro nel database, perché chi ne ottenesse una copia potrebbe entrare in tutti gli account. Tutti i comandi tranne `--reset` aprono il database in sola lettura.

Un QA reale ha scritto i test su database sintetici e segnalato tre difetti minori, corretti dal Lead: errori SQLite non gestiti durante il reset, pausa senza terminale interattivo e mancato avviso per gli account disattivati. Il reset è stato provato solo su copie.

## 22 dicembre 2026 · Finestre informative nei grafici e colore della media

Il proprietario trovava la media del gruppo poco distinguibile dalla barra della squadra. Il velo bianco è sostituito da un colore calcolato per squadra, con tinta ruotata di 12° e luminosità ridotta fino a un contrasto di almeno 2:1. Con il velo, Mercedes arrivava solo a 1,26:1.

La barra informativa sotto l'istogramma è sostituita da una finestra accanto al dato, con potenziale, media e valore personale. La stessa finestra nei punti cumulati mostra giocatore, Gran Premio e punti del punto più vicino, entro 40 pixel. A pari punti nello stesso round elenca tutti i giocatori, perché le linee si sovrappongono. I giocatori nascosti dalla legenda sono esclusi. Per tastiera e lettori di schermo resta la tabella «Valori per round».

Data Science, Frontend e QA reali hanno lavorato su file separati. La QA ha trovato che la finestra non si apriva appena oltre il bordo del grafico, vicino a «Via» e all'ultimo round; il Lead ha corretto l'area sensibile. Django check, 263 test isolati e 5 test Chromium superati. Il Lead ha controllato la resa su una copia del database del gruppo; l'originale non è stato modificato. Restano da provare un telefono reale, Firefox e Safari.

## 22 dicembre 2026 · Media del gruppo e valore personale nel grafico

Su richiesta del proprietario, l'istogramma del potenziale offre le modalità Punti e Tick e confronta tre valori sulla stessa scala. La barra piena è il potenziale, la parte più chiara è la media del gruppo e la tacca nera è il risultato personale. Il lavoro era stato avviato in Codex, con la media in azzurro e più stretta. Ora ha la larghezza della barra e una tinta più chiara del colore della squadra, ottenuta con un velo bianco al 45%. La media non può superare il potenziale, quindi il velo resta sempre dentro la barra.

La media divide per tutti i giocatori con almeno un pronostico chiuso nella stagione, anche chi non ha guadagnato nulla con quel pilota. Nel 2026 sono nove. Per Antonelli il potenziale è 85, la media 258/9 = 28,7 e il valore di Michele 30. La definizione è in [docs/analytics.md](analytics.md).

Frontend e QA reali hanno lavorato su file separati. La QA verifica in Chromium larghezza, allineamento e colore della media nelle due modalità a 375 e 1340 px. Django check, suite di 260 test isolati e 4 test Chromium superati. Il Lead ha controllato gli screenshot su una copia del database del gruppo; l'originale non è stato modificato.

## 22 dicembre 2026 · Correzioni al grafico e tick persi

Il proprietario ha segnalato un istogramma non renderizzato e il disallineamento delle schede Piloti più scelti e Punti per pilota. Frontend ha sostituito le barre a dimensione CSS con rettangoli SVG a dimensione esplicita, mantenendo valori numerici, sigle e colori. Le intestazioni delle due schede condividono l'altezza su desktop, incluse le guide e i selettori. Aggiornato l'identificatore di cache CSS. In I miei piloti, la prima tabella si intitola «Migliori amici» e la seconda offre Punti/Tick. Le due modalità ordinano le perdite in ordine decrescente, escludono le righe con perdita zero e mantengono i totali della stagione.

Data Science ha riutilizzato i tick effettivi dell'Hit rate e calcolato il massimo ottenibile con un pronostico perfetto dagli esiti ufficiali. Ogni posizione vale un tick più al massimo un tick bonus se disponibile. Un podio completo offre due tick per posizione, una pole ufficiale offre un secondo tick quando è disponibile anche il podio completo. Il Lead ha interpretato la nuova modalità come coerente con la definizione già approvata dell'Hit rate. La specifica è in [docs/analytics.md](analytics.md).

Tre specialisti reali hanno collaborato. QA ha superato 40 test mirati e due test Chromium a 375 e 1340 px. I rettangoli del grafico sono stati misurati direttamente nel browser, verificando dimensioni positive, proporzioni, colore e altezza nulla per un pilota a zero. Il Frontend ha collaudato anche 821 e 900 px, confermando l'allineamento nelle tre modalità e con la guida aperta. Su copia temporanea del gruppo il Lead ha verificato 308 punti e 176 tick potenziali dello storico 2026, l'ordine e i totali delle due modalità per tutti i dieci iscritti; 2027 e compile_test hanno zero punti e tick potenziali. Il catalogo inglese è aggiornato. Django check superato. Il database reale conserva dimensione e data di modifica.

Le prime due suite seriali hanno rilevato un singolo errore intermittente ciascuna, rispettivamente sui colori dei giocatori e su una richiesta ripetuta della pagina personale. QA ha riprodotto il primo errore simulando l'arretramento dell'orologio e ha reso deterministico l'ordine temporale delle chiamate nel solo fixture di test UIBase. I 40 test di `game.test_scenarios_ui` sono tutti superati. Una prova parallela ha incontrato una mancata valutazione nel test delle sostituzioni e un errore del runner nel serializzare il traceback. La suite finale seriale è passata interamente con 259 test su database isolato.

## 22 dicembre 2026 · Punti potenziali e navigazione delle statistiche

Su richiesta del proprietario, la stagione cambia al momento della selezione, mantenendo la destinazione appropriata alla pagina corrente. Il pulsante di invio è disponibile come alternativa quando JavaScript è disattivato. La spiegazione di ogni statistica è ora una guida a scomparsa autonoma all’interno della sua scheda.

Il nuovo istogramma verticale «Punti potenziali per pilota» somma i risultati ufficiali delle sessioni chiuse della stagione senza bonus (pole 5, P1 2, P2 3, P3 4). Include tutti i piloti iscritti alle sessioni, anche a zero; le barre sono ordinate per punti decrescenti e cognome, con sigle e colori di squadra. La seconda tabella «Punti persi per pilota» in I miei piloti sottrae i punti base ottenuti dal titolare dai potenziali per ciascun pilota. La metrica riusa la selezione degli esiti ufficiali esistente e aggiunge una sola interrogazione per il roster stagionale. I testi nuovi sono tradotti anche in inglese. La definizione completa è in [docs/analytics.md](analytics.md).

Il Lead ha avviato tre specialisti reali, Data Science per il calcolo, Frontend per le pagine e QA per le verifiche indipendenti. Su copia temporanea del database del gruppo, 25 piloti e 308 punti potenziali del 2026 sono stati confrontati con tutti gli esiti ufficiali, e la differenza rispetto ai punti base è risultata corretta per tutti i dieci iscritti. Nel 2027 e in compile_test i 22 piloti hanno zero punti potenziali. Le due pagine inglesi restituiscono HTTP 200 con le nuove traduzioni. Il database reale è stato letto tramite copia SQLite e non modificato. La QA ha eseguito 35 test analytics e due collaudi Chromium a 375 e 1340 px. La prima suite completa ha individuato due asserzioni di riservatezza che controllavano l’intera pagina personale, includendo ora il roster pubblico della seconda tabella. Sono state aggiornate per verificare separatamente i dati personali delle due tabelle. Quattro test mirati di riservatezza e punti personali OK. Django check e suite finale di 258 test isolati superati. Il proprietario sta provando l'applicazione in locale.

## 22 dicembre 2026 · Affidabilità del tunnel rapido

Il proprietario ha segnalato ritardi ripetuti nella risoluzione di un indirizzo `trycloudflare.com`. Il Lead ha verificato che l'indirizzo segnalato restituiva NXDOMAIN sia tramite il resolver WSL sia tramite il resolver pubblico Cloudflare. Sono stati avviati due specialisti reali, backend per `scripts/run_tunnel.py` e QA per `game/test_tunnel.py`.

Il controllo del collegamento ora verifica HTTPS e la pagina di login, con certificato e nome host originali. Se il percorso locale fallisce, usa DNS-over-HTTPS tramite Cloudflare e Google. I controlli ripetuti sullo stesso URL avvengono a distanza di 15 secondi durante il recupero e 60 secondi quando il DNS locale funziona. Il monitor rimane reattivo all'arresto dei processi anche durante verifiche lente. Si evita la ricreazione automatica del Quick Tunnel, che cambierebbe l'indirizzo e potrebbe produrre HTTP 429. Il README documenta i messaggi e il comportamento. Nessuna modifica al DNS di sistema o al database del gruppo.

La QA indipendente ha superato 42 test mirati, inclusi 11 nuovi casi su DNS, TLS, risposta di login, recupero e chiusura dei processi. Il Lead ha superato Django check e la suite finale di 256 test isolati. La verifica di un indirizzo reale con un database temporaneo evidenzia ancora un ritardo fuori dal controllo dello script: dopo circa due minuti i resolver locale e pubblico continuavano a restituire NXDOMAIN. Durante i 200 secondi massimi di collaudo il monitor ha mantenuto lo stesso link senza dichiararlo pronto, ma non è riuscito a confermare HTTPS. Gunicorn e cloudflared sono stati arrestati ordinatamente al termine e il database temporaneo è stato eliminato.

Cloudflare dichiara che i Quick Tunnel sono temporanei e senza garanzia di disponibilità. Un tunnel nominato con un dominio gestito consentirebbe un indirizzo persistente, mantenendo l'applicazione sul PC; questa configurazione dipende dalla decisione del proprietario e dalla disponibilità di account e dominio. [Documentazione Cloudflare](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

## 21 dicembre 2026 · Reset della stagione di prova

Su richiesta del proprietario, l’azione riservata ad Ada ora azzera una stagione di prova: elimina pronostici, risultati e punteggi collegati, mantiene stagione, GP, sessioni e anagrafiche, e riapre le finestre di voto. Rotta, vista e conferma sono state rinominate per riflettere il reset. Nel database `gruppo.sqlite3` non risultava la stagione `compile_test` descritta nella verifica precedente; prima dell’intervento il Lead ha salvato una copia SQLite privata in `.local/`, poi ha ricreato la stagione con il comando ripetibile e applicato il reset. Verifica diretta: stagione presente, 5 GP, 10 sessioni, 220 iscrizioni pilota/sessione, zero pronostici e risultati, 10 finestre senza chiusura né scadenza. Django check e tutti i 245 test isolati superati.

## 21 dicembre 2026 · Dashboard più compatta

Il proprietario ha richiesto la normalizzazione visuale delle barre Hit rate a 100% del massimo osservato, mantenendo i valori reali fino al 200%. Data science (`gpt-6.2-sol`) ha riutilizzato la normalizzazione relativa delle altre barre, con 33 test analytics isolati. Frontend (`gpt-6.2-sol`) ha semplificato le etichette della media, Hit rate e precisione, mantenendo frazioni e percentuali per quest’ultima e i numeri della partecipazione. Le definizioni sono raccolte nel menu «Come leggere le statistiche» di stile coerente con «Come si gioca», accessibile da tastiera, scrollabile, chiudibile con Escape e click esterno. Collaudo Chromium a 375 e 1340 px superato, senza overflow o errori JS. Il Lead ha aggiornato le traduzioni e le prove delle viste; su copia privata del gruppo, 45,6% nello storico e 125% in compile_test occupavano l’intera barra, punti invariati. Il tunnel è stato aggiornato ricaricando solo Gunicorn, login e CSS aggiornato HTTPS 200. Suite finale di 245 test isolati superata dopo aver aggiornato il selettore del test Migliori amici, che intercettava anche il titolo nella nuova guida.

## 21 dicembre 2026 · Denominatore Hit rate confermato

Il proprietario ha precisato che il denominatore è il numero di scelte valutate. Il tick bonus è aggiuntivo: massimo 2 tick per scelta, Hit rate = 100 × tick / scelte, scala 0–200%. Una scelta esatta senza bonus vale 100%, con almeno un bonus vale 200%. La stessa formula vale in Punti per pilota e Migliori amici. Data science (`gpt-6.2-sol`) ha aggiornato il conteggio e verificato 32 test analytics isolati. Frontend (`gpt-6.2-sol`) ha verificato in Chromium a 375 e 1340 px i valori 200% (4/2 e 2/1), 100% (1/1), barre rispettivamente piena e a metà, e selettori indipendenti. Il Lead ha aggiornato descrizioni bilingui e verificato su copia privata del gruppo formula e limiti dei tick; classifica invariata (775 punti del 2026 e 56 in compile_test al momento del controllo). In compile_test il tasso aggregato massimo era 125%. Aggiornati ordinatamente i worker Gunicorn dello stesso tunnel, login HTTPS 200. Django check e la suite di 244 test isolati sono passati.

## 21 dicembre 2026 · Hit rate in Migliori amici

Su richiesta del proprietario, aggiunta la terza modalità Hit rate nella tabella Migliori amici. Per ogni giocatore si mostra la coppia con il tasso più alto, numero di scelte, tick/occasioni e posizione condivisa a pari tasso. In caso di parità tra i piloti di un giocatore prevalgono più scelte, poi cognome. I due selettori della dashboard sono indipendenti. Data science e frontend (`gpt-6.2-sol`) hanno verificato 32 test analytics isolati e il flusso Chromium a 375 e 1340 px. Lead: Django check e 244 test seriali isolati OK, copia privata del gruppo verificata (9 coppie storiche, 3 di prova; tasso massimo corretto e massimo due tick per scelta). Ricaricati i worker Gunicorn del tunnel esistente, login HTTPS 200.

## 21 dicembre 2026 · Chiarimento Hit rate

Il proprietario ha precisato che una singola scelta esatta riceve un tick base e al massimo un tick bonus, anche se contribuisce sia al podio perfetto sia al weekend perfetto. Il denominatore è simmetrico: un’occasione base e al massimo un’occasione bonus, quando ottenere almeno un bonus è possibile. Due scelte dello stesso pilota nel weekend perfetto (pole e P1) valgono 4/4; una scelta podio vale 2/2. Data science (`gpt-6.2-sol`) ha corretto il conteggio e verificato 32 test analytics isolati. Il Lead ha aggiornato la descrizione bilingue e controllato su copia privata del gruppo che tick ≤ occasioni ≤ 2 × scelte e che tutti i punti attribuiti ai piloti coincidano con la classifica (775 nel 2026 e 56 in compile_test al momento della verifica). Il server è stato aggiornato con reload ordinato dei worker Gunicorn, mantenendo lo stesso tunnel e verificando login HTTPS 200. Django check e la suite di 244 test isolati sono passati.

## 21 dicembre 2026 · Cancellazione di prova e metriche per pilota

Il proprietario ha richiesto la cancellazione di una stagione da parte del gestore, la modalità Hit rate e la redistribuzione del bonus di 5 punti. Il Lead ha interpretato il bonus come quello aggiuntivo del weekend perfetto, con 2 punti al poleman e 1 a ciascuna posizione del podio. I totali dei giocatori, incluso il bonus di 6 punti del podio e i 5 punti base della pole, sono conservati. La nuova attribuzione vale in tutte le analisi per pilota, anche sullo storico. Hit rate è il rapporto tra tick ottenuti e occasioni di tick, su scala 0–100%. Per ogni scelta valutata si conta un’occasione base, per ogni posizione del podio anche l’occasione bonus podio, e quando entrambe le sessioni hanno esito ufficiale una per il bonus weekend. Un pilota scelto per due posizioni ha due contributi al bonus weekend. La cancellazione definitiva è disponibile per le stagioni con nome di prova e non anno numerico, previa conferma; la scelta di perimetro e del denominatore resta modificabile in base al riscontro del proprietario.

Incarichi effettivi: backend, data science, frontend e QA indipendente (`gpt-6.2-sol`). Backend ha implementato una cancellazione atomica protetta da POST, CSRF, permesso di gestore e conferma; i GP, le finestre esclusive, pronostici, revisioni, punti ed esiti sono rimossi, account, anagrafiche e altre stagioni preservati. Data science ha aggiornato aggregazioni, test e rettifiche. Frontend ha integrato i tre modi Punti per pilota, le note e il pulsante in Gestione GP, verificati in Chromium a 375 e 1340 px. QA ha verificato 34 test isolati e la coerenza di metriche, permessi, segretezza e cancellazione.

Il Lead ha superato Django check, verifica delle migrazioni e 244 test seriali isolati. Su una copia privata del gruppo, la somma dei punti attribuiti ai piloti coincide con la classifica (775 nel 2026, 56 in compile_test al momento del collaudo), Hit rate compreso in 0–100; cancellazione di compile_test sulla copia riuscita, dati delle altre stagioni e account preservati. Nessuna cancellazione eseguita sul gruppo. I worker Gunicorn del tunnel esistente sono stati ricaricati ordinatamente e sostituiti mantenendo il medesimo processo Cloudflare; login HTTPS e CSS HTTP 200, nuova rotta di cancellazione senza login HTTP 302.

## 21 dicembre 2026 · Correzione del collaudo compile_test

Il proprietario ha segnalato che il menu piloti non si apriva e il link del tunnel non caricava. Il database reale ha tutte le dieci finestre aperte e 22 piloti attivi per sessione; sulla copia privata il Lead ha verificato quattro menu da 23 opzioni (incluso il segnaposto), selezione e salvataggio a 375 e 1340 px. Il problema del widget personalizzato non è stato riprodotto in Chromium. Per consentire comunque il collaudo, frontend e UX (`gpt-6.2-sol`) ha lasciato i menu nativi del browser in `compile_test`, mantenendo il widget nel 2027. La modifica è nel solo JavaScript e non richiede il riavvio del server. I test Chromium indipendenti hanno verificato selezione, modifica, salvataggio e menu 2027. Il proprietario ha poi confermato che, dopo l’aggiornamento della pagina, l’elenco si apre e il pronostico si salva. Il Lead ha superato Django check e la suite di 242 test isolati; la regressione Chromium è stata salvata in `game/browser_season.py` e rieseguita con esito positivo.

Backend (`gpt-6.2-sol`) ha verificato le migrazioni su database sintetico, 31 test del tunnel e riscontrato un HTTP 429 durante la creazione di un nuovo indirizzo. Il log reale fornito dal proprietario mostrava invece Gunicorn avviato e l'avviso DNS. Il Lead ha verificato che il dominio del tunnel esistente rispondeva su resolver pubblici mentre il resolver locale restituiva NXDOMAIN; successivamente anche il resolver locale lo ha risolto e il login ha restituito HTTPS 200. Il file JavaScript aggiornato è stato verificato sullo stesso tunnel con HTTP 200. Nessuna modifica al database del gruppo, nessun nuovo indirizzo necessario.

## 21 dicembre 2026 · Stagione di collaudo compile_test

Su richiesta del proprietario, aggiunta nel database `gruppo.sqlite3` la stagione `compile_test`, selezionabile per nome e indipendente da 2026 e 2027 nei pronostici, negli esiti e nelle statistiche. Contiene cinque GP fittizi, 22 piloti della griglia 2027 e dieci finestre aperte senza limite automatico. Ada chiude pole e podio separatamente da Gestione GP. La stagione 2027 resta quella proposta all'accesso. Il modello conserva il campo anno per le stagioni numeriche e introduce una chiave per le stagioni di prova. Una finestra con apertura e senza scadenza termina al momento della chiusura manuale; i controlli lato server preservano il blocco e la riservatezza. Le anagrafiche piloti e squadre rimangono condivise.

Il Lead ha incaricato architettura e database (`gpt-6-luna`) e QA indipendente (`gpt-6.2-sol`) in contesti separati, su richiesta di modelli più piccoli. Lo specialista database ha predisposto schema e comando iniziali; il Lead ha corretto la creazione delle finestre e la rosa, integrato navigazione, salvataggi e traduzioni. QA ha aggiunto e superato tre test isolati per idempotenza, compilazione, confini della chiusura, segretezza, autorizzazioni e rettifica da 25 a 15 punti.

Il Lead ha creato un backup SQLite protetto in `.local/`, applicato le migrazioni 0006 e 0007 su una copia privata e verificato la ripetibilità del comando. Dopo l'installazione sul database del gruppo, il confronto di tutte le 25 tabelle originali ha verificato che ogni record precedente è conservato. Integrità SQLite e riferimenti esterni OK; 24 GP del 2026, 24 del 2027, 5 di `compile_test` con tutte le 10 finestre aperte e Ada gestore attivo. Django check, 41 test mirati e suite seriale finale di 242 test superati su database isolato. La prima esecuzione generale ha rilevato un errore intermittente nella verifica delle righe di classifica (test superato singolarmente e nella seconda esecuzione completa). Con le impostazioni del tunnel, su copia privata, verificati host HTTPS, CSRF, invio, chiusura riservata al gestore, pubblicazione e classifica. Il tunnel pubblico resta da aprire per la prova effettiva degli amici.

## 21 dicembre 2026 · Ultime attività MVP

Il proprietario ha richiesto la scelta della lingua (italiano predefinito e inglese), il collaudo del link di accesso Cloudflare dal PC e istruzioni di hosting nel README. Per la prova ogni giocatore ha un nome utente fisso e può cambiare la password. L'identità interna Django e l'iscrizione continuano a collegare pronostici, punti e storico; non è necessario cambiare lo schema. Il recupero d'accesso avviene mediante una nuova password generata dal comando amministrativo `giocatori reimposta`, poiché nel database le password sono hash unidirezionali.

Il link condiviso è l'URL temporaneo del tunnel, con autenticazione personale. Il successivo indirizzo stabile e l'hosting sempre disponibile saranno discussi dopo l'MVP. Per il collaudo pubblico il Lead usa un database sintetico isolato, così i dati del gruppo rimangono riservati durante le prove.

Incarichi effettivi: frontend e UX (`gpt-6.3-astra`, high) per interfaccia e cataloghi, backend (`gpt-6.3-astra`, high) per account e tunnel, QA (`gpt-6.2-sol`, medium) per regressioni e revisione indipendente. Il Lead integra, collauda e aggiorna la documentazione.

La lingua è selezionata dalle bandiere nel login e nella navigazione, conservata in un cookie del browser e applicata ai testi dell’interfaccia, ai messaggi di validazione, alle statistiche e ai controlli dei grafici. La preferenza rimane dopo logout e login sullo stesso indirizzo. Catalogo Django inglese in `locale/en/LC_MESSAGES/`, con `.mo` incluso. L'account mostra il nome utente in sola lettura. Il tentativo di rinomina via POST viene respinto. Il cambio password richiede la precedente e aggiorna la sessione corrente; il reset amministrativo invalida le sessioni vecchie. Le credenziali iniziali si comunicano individualmente.

Il tunnel attende conferma della connessione Cloudflare e risposta Gunicorn. Se il DNS locale non risolve entro dieci secondi, mostra un link da verificare. Gestisce HTTP 429 durante la creazione e arresta i processi in caso di errore. Il login via tunnel limita gli invii a 12 per IP in 60 secondi, con contatore SQLite temporaneo condiviso fra worker e identificatore IP sotto forma di HMAC. Il README documenta avvio, link, iscritti, reset, DNS, fermata e hosting futuro.

**Verifiche del Lead:** `manage.py check` superato, `makemigrations --check --dry-run` senza modifiche, suite seriale di 236 test superata con database isolato, successiva verifica mirata di 43 test account/tunnel/i18n su configurazione finale superata. La prima esecuzione integrata è servita a individuare regressioni di template durante il lavoro, corrette dagli specialisti. La prova parallela ha avuto un errore intermittente di Versus, mentre il caso singolo e l'intera suite seriale sono verdi. Il collaudo HTTPS reale dal PC è riuscito con database sintetico dopo la propagazione DNS: pagina italiana, passaggio all'inglese con CSRF, login, account e file CSS. Nei tentativi iniziali Cloudflare ha risposto NXDOMAIN e HTTP 429; lo script ora segnala questi casi. Il tunnel è stato arrestato e i dati sintetici eliminati. Il database reale ha mantenuto dimensione e data di modifica.

**Revisioni indipendenti:** QA ha verificato quattro regressioni nuove, 35 test di account e tunnel, Chromium per l'account a 375 e 1340 px e il lancio/fermata con Cloudflared simulato. Backend ha verificato 43 test mirati, quattro processi concorrenti sul limitatore (12 richieste accettate su 40) e la gestione del DNS negativo. Frontend ha verificato i flussi bilingui con Chromium a 375 e 1340 px, incluso login, pronostici, grafici, classifica, account e ritorno all'italiano, senza overflow orizzontale o errori JS.

**Aperto:** prova dell'amico su un telefono fisico, con account reale. Il proprietario può avviare il gruppo seguendo il README. Hosting stabile e PostgreSQL rimangono da discutere dopo l'MVP. Nessun server pubblico lasciato attivo.

## 20 dicembre 2026 · Navigazione multistagione e account personale

Il proprietario ha richiesto la scomparsa di Ada dai pronostici della lega, la posizione persistente dello slider dei GP, il selettore 2026/2027 e la gestione delle proprie credenziali. Il Lead ha avviato architettura e database per l'importazione, frontend e UX per navigazione e pronostici, backend per la pagina account e QA per la revisione indipendente.

Il selettore conserva l'anno durante la navigazione fra GP, classifica, statistiche e account. Lo slider conserva lo scorrimento separatamente per stagione e scheda del browser. Un gestore privo di pronostici pubblici resta fuori dalla tabella dei pronostici, anche quando ha appena votato in una sessione ancora aperta. I gestori che partecipano al gioco compaiono dopo la pubblicazione delle loro scelte.

Lo storico 2026 integrato è consultabile in sola lettura. La stagione è già rappresentata nel modello dati. La migrazione 0005 aggiunge `Membership.historical_only` per distinguere eventuali giocatori presenti soltanto nello storico. Il comando `unisci_storico_2026` importa da SQLite in sola lettura e verifica i punteggi per ogni pronostico dopo il ricalcolo, in una transazione unica. I riferimenti a piloti e squadre esistenti sono riutilizzati preservando le correzioni del gruppo. Gli account associati mantengono ID e credenziali. Il proprietario ha fornito la mappa dei nomi, autorizzato l'accesso immediato per gli altri sei giocatori con le password storiche già distribuite e scelto Ada come unico gestore, con nuova password privata.

Con autorizzazione esplicita, il Lead ha installato atomicamente `gruppo.sqlite3` dopo il collaudo su copie private, a server fermo. Sono presenti 24 GP del 2026 archiviato, 356 pronostici, 775 punti verificati e 24 GP del 2027. Tutti i dieci account sono attivi, con le credenziali preesistenti dei tre giocatori del gruppo e quelle storiche dei sei aggiunti preservate. Lo storico sorgente è intatto. Il backup originale, la mappa e la nuova password di Ada sono conservati in file locali protetti ed esclusi da Git. Verifica di integrità SQLite e riferimenti esterni superata dopo l'installazione.

Il proprietario ha confermato che il nome modificabile è il nome utente di accesso. La pagina account usa la stessa identità Django per pronostici e classifica, verifica l'unicità del nome e salva solo le credenziali dell'utente collegato. Per la password richiede quella precedente e applica i validatori Django; la sessione corrente resta attiva e le altre sessioni vengono invalidate.

Il Lead ha verificato che le migrazioni siano complete, che il ricalcolo preservi i punteggi e che l'iscrizione di un ex giocatore storico richieda un'abilitazione esplicita. La QA indipendente ha superato i 16 test nuovi mirati, rilevando un'aspettativa sul vecchio URL della pagina «I miei piloti» durante i test di regressione; il Lead ha ripristinato l'URL precedente nelle partite con una sola stagione e verificato il caso. Django check e la suite finale di 226 test sono superati su database isolato. I tre collaudi Chromium comprendono slider a 375 e 1340 px, selettore stagione, cambio nome e password e due weekend della demo. Sulla copia integrata tutte le 48 pagine GP hanno restituito HTTP 200. PostgreSQL non è stato collaudato.

## 20 dicembre 2026 · Preparazione stagione 2027

Il proprietario ha scelto di confrontare nel Versus solo dati pubblici e di contare le occasioni di partecipazione dall'inizio della stagione per tutti gli iscritti. La tabella Versus usa esclusivamente le scelte delle sessioni chiuse con esito ufficiale. La metrica di partecipazione applicava già questo denominatore, ora verificato anche con un'iscrizione tardiva.

Sono stati avviati quattro specialisti in contesti separati: architettura e database per l'importazione 2027, backend per Gestione GP e calendario vuoto, data science per Versus e metriche, QA per la revisione indipendente. Il Lead ha verificato le consegne, integrato i due nuovi circuiti e il tracciato reale di Monza nel login. Il gestore può correggere il cognome mostrato e il colore della squadra. I campi sono condivisi tra i GP: una correzione aggiorna anche le visualizzazioni storiche dello stesso pilota o squadra.

Il comando `stagione_2027` prepara 24 GP con 48 sessioni, 22 piloti e 11 squadre. Mantiene i dati dei GP già presenti e usa una transazione unica. Le finestre di Monaco sono condivise. Calendario, orari e numeri dei piloti sono stati confrontati con le fonti [Formula 1](https://www.formula1.com/en/racing/2027), [orari ufficiali](https://www.formula1.com/en/latest/article/official-grand-prix-start-times-for-2027-f1-season-confirmed.1rQfmyNMmlfKoSXqRXuP6G.1rQfmyNMmlfKoSXqRXuP6G) e [lista FIA del 18 dicembre](https://www.fia.com/sites/default/files/2027_f1_entry_list_0.pdf#page=1). Le aperture provvisorie sono giovedì alle 18:00 (Europe/Vienna), la palette è quella 2026 e il gestore deve confermare il limite del giro di formazione prima del GP. L'importazione sulla partita vera resta da eseguire su indicazione del proprietario, come da [README](../README.md). Il database `gruppo.sqlite3` non è stato toccato.

La revisione QA indipendente ha superato 27 test mirati, più prove su SQLite in memoria che hanno verificato tutte le pagine dei 24 GP, login, permessi, CSRF, tracciati, bandiere e segretezza Versus. I 195 test iniziali erano tutti verdi su Python 3.13.14. Il collaudo Chromium della demo, avviato su un database isolato con autorizzazione, è stato completato con successo. La prima esecuzione integrata ha segnalato un nome completo nel nuovo menu del gestore, corretto mantenendo il formato sigla e cognome. Il Lead ha rieseguito `manage.py check` senza errori e `manage.py test` con 209 test superati su database di prova isolato. PostgreSQL e concorrenza non sono stati collaudati.

## 20 dicembre 2026 · Demo locale per il proprietario

Il Lead ha ripreso l'ultima consegna dalla conversazione CLI del progetto in Ubuntu. Per la prova del proprietario ha creato `demo-prova-locale.sqlite3`, applicato le migrazioni e inizializzato due account e due GP. Un database distinto permette di chiudere e rettificare le gare durante il collaudo del team lasciando giocabili quelle del proprietario. Il server ascolta su `127.0.0.1:8000`. La pagina di accesso ha restituito HTTP 200 da Ubuntu e da Windows. Il [README](../README.md) riporta account, istruzioni di riavvio e risultati attesi.

I controlli Django e delle migrazioni sono passati. I 19 test iniziali sono passati su un database creato e distrutto dal runner. In Chromium il primo tentativo rilevava 393 px di larghezza a fronte di uno schermo da 375 px sulla classifica. La misura avveniva durante il caricamento, prima dell'arrivo di `analytics.css`. Il test ora attende l'evento `load`. La prova completa ha verificato login, invii, chiusure, risultati, sei sezioni statistiche e logout con due sessioni indipendenti a 375 e 1340 px. I punteggi finali sono 50 per Ada e 30 per Bruno.

## Ripresa e organizzazione della skill

Il proprietario ha richiesto che la skill richieda `status.md` per la ripresa e `reports/` per le consegne. La copia locale della skill è stata aggiornata. L'obiettivo successivo è completare e collaudare la demo locale; il mandato di ripresa e i controlli richiesti sono in [status.md](../status.md). La ripartenza automatica non è stata configurata.

## 20 dicembre 2026 · Ripristino del protocollo del team

Su richiesta del proprietario, il Lead ha esaminato la skill effettiva in `instantiate-research-team/SKILL.md` e predisposto [brief](../BRIEF.md), [protocollo del team](../TEAM.md), [stato corrente](../status.md) e modello di handover. La skill richiede un brief e comunicazione verificabile, ma non prescrive `reports/`, file di stato o modelli specifici; questi strumenti sono stati aggiunti per rispondere alla richiesta del proprietario. Le decisioni di prodotto e il backlog rimangono validi. I profili non fissano un modello: i subagenti ereditano quello del Lead salvo override esplicito autorizzato. La presenza dei profili non dimostra l'avvio di agenti né una revisione indipendente.

## B2 · Scelte approvate e regolamento futuro

Confermati `session_entries` e la separazione tra `predictions`, `revisions` e `picks`. Il primo rappresenta la partecipazione del pilota alla sessione. Le altre tre tabelle distinguono il pronostico, i suoi salvataggi e le singole scelte.

Creata l’[epica Regolamento 2027](https://github.com/michele-try/formula-1-webapp/issues/23) con la [proposta di bonus anticipato](https://github.com/michele-try/formula-1-webapp/issues/24). Entrambe sono in Backlog, P2, fuori dalla milestone MVP. Un voto salvato prima delle qualifiche potrebbe essere ancora modificabile. Per premiare la rinuncia alle modifiche occorrerebbe registrare il blocco esplicito, come descritto nella [nota di progettazione](database_design.md#estensione-futura-blocco-volontario). Nessuna modifica alle 16 tabelle o ai punti attuali.

## Progettazione B2 · Modello logico in revisione

**Decisione confermata** — Un podio parziale si può inviare dopo un avviso e una conferma. Vietato ripetere lo stesso pilota. Il gruppo predefinito usa finestre condivise.

**Proposta** — [Schema ER](schema_er.png) e [confronto con il modello iniziale](database_design.md). Il pronostico appartiene all’iscrizione e alla sessione. Ogni modifica aggiunge una revisione. Ogni posizione compilata produce una scelta. La classifica somma una sola riga di punteggio per pronostico valutato. Sommare dopo la join con le scelte moltiplicherebbe i punti per il numero di posizioni compilate.

**Verifica preliminare** — In SQLite in memoria, con dati sintetici e un sottoinsieme del modello, verificati la query della classifica, i vincoli sui duplicati, un podio senza P2, un invio comune a Monaco, il filtro per gruppo e la visibilità dopo la pubblicazione. Con punteggi di esempio aggiornati due volte, la query restituisce 25, 15 o 10 secondo la rettifica. Restano da implementare e provare su PostgreSQL il calcolo automatico, le migrazioni, i permessi e la concorrenza degli invii.

**Passo successivo** — Prima delle migrazioni, decidere cosa succede al voto quando un pilota viene sostituito. Le raccomandazioni per Q3 assente e parità sono nella proposta.

## 20 dicembre 2026 · Un solo gruppo e voti segreti

L'MVP ha un solo gruppo predefinito, senza gestione delle leghe. Conserviamo l'iscrizione come riferimento di pronostici e punti. Con un vincolo univoco su iscrizione e sessione potremo aggiungere gruppi con voti indipendenti senza cambiare la chiave dei pronostici. Il primo collaudo usa due amici e due GP nello stesso gruppo.

Ogni voto è segreto fino alla rispettiva chiusura. I duplicati nel podio sono vietati. Una posizione vuota nello storico non permette di distinguere una mancata scelta da un errore di trascrizione. Per i nuovi podi parziali si propone un avviso prima della conferma. La verifica Python e la vista delle celle restano nella cartella privata esclusa da Git.

## 20 dicembre 2026 · Regole e verifica dello storico

**Avanzamento** — Collegato il repository al [Project 2](https://github.com/users/michele-try/projects/2/views/1) tramite GitHub CLI e API. Archiviate le due vecchie schede senza cambiare lo stato delle issue originarie. Verificate [5 epiche e 17 sotto-attività](https://github.com/michele-try/formula-1-webapp/milestone/1) con ruolo, priorità, stato e milestone. Il [backlog](backlog.md) collega ogni issue. A1 è in revisione. A2, B1 e D3 sono pronti. Le altre 18 schede sono nel Backlog. P0 identifica il percorso di gioco e il collaudo, P1 le visualizzazioni da completare entro lo stesso MVP.

**Decisioni** — Pole Q3 e podio della gara lunga, punteggi per sessione approvati, fonti gratuite in differita, leghe private e [sei visualizzazioni](analytics.md). Le finestre di Monaco si chiudono insieme a Q1. Negli altri GP la pole chiude a Q1 e il podio all'inizio del giro di formazione. Il [regolamento](game_rules.md) distingue le regole dalle proposte tecniche.

### Perché una rettifica in qualifica può cambiare i punti della gara

Il foglio di riferimento somma 2 + 3 + 4 per le posizioni esatte, 6 per il podio perfetto, 5 per la pole e altri 5 se si indovina tutto. Se viene cancellato il giro del poleman e il pronostico non è più corretto, un weekend perfetto passa da 25 a 15. Il ricalcolo deve quindi aggiornare anche il bonus combinato, in un'unica transazione sul weekend. Per le statistiche tenere distinta la ripartizione tra piloti dal punteggio per sessione.

**Verifica locale su dati privati** — Ricalcolati i punteggi dalle scelte e dai risultati del foglio 2026. Tutti i confronti per giocatore e GP con risultato e tutti i totali stagionali coincidono con i valori salvati. La verifica riguarda la coerenza interna del foglio. Conservare gli invii storici incompleti e segnalare i duplicati. Gli orari di voto mancano, quindi lo storico non alimenta gli istogrammi temporali. I file originali restano fuori da Git.

### Prova delle fonti gratuite · D3

[OpenF1](https://openf1.org/docs/) ha restituito per Monaco 2024 il numero 16 con 70,270 secondi in [Q3](https://api.openf1.org/v1/session_result?session_key=9519) e 16, 81, 55 nelle [prime tre posizioni di gara](https://api.openf1.org/v1/session_result?session_key=9523). Selezionare le posizioni 1, 2 e 3 esplicitamente, perché alcuni record hanno posizione nulla. Il test copre un weekend. Restano da verificare cancellazioni e rettifiche successive. [Jolpica](https://api.jolpi.ca/ergast/) ha richiesto una verifica interattiva al client automatico. Prima scelta proposta per la prova di importazione — OpenF1 con conferma amministrativa degli esiti dubbi.

**Prossimo passo** — Definire le chiavi di lega, iscrizione e sessione e verificare lo schema con due leghe e un utente in comune. I risultati sportivi possono essere condivisi, mentre voti e punteggi dipendono dall'iscrizione.

## 20 dicembre 2026 · Configurazione del team

**Obiettivo** — Giocare un weekend completo in locale prima dell'inizio della stagione 2027. L'accesso via web per gli amici è il passo successivo. Chiarire se debba essere pronto già per il primo GP.

**Prova di accettazione proposta** — Due amici accedono con account distinti, vedono il prossimo evento e salvano pronostici diversi. Alla scadenza il server blocca le modifiche. Un amministratore registra i risultati. Classifica e grafici coincidono con il conteggio manuale, anche dopo una rettifica. Il secondo weekend permette di verificare l'andamento dei punti.

### Team e responsabilità

| Ruolo | Responsabilità | Verifica |
|---|---|---|
| Project Lead e Product Manager | Priorità, requisiti, Kanban, sintesi e unico contatto con il proprietario | Il proprietario decide le regole del gioco e i cambi di perimetro |
| Architettura e database | Modello, vincoli e migrazioni | Backend verifica le operazioni, Dati verifica le query |
| Backend e sicurezza | Accesso, permessi, scadenze e punteggi | QA prova i casi limite |
| Analisi e visualizzazione dati | Metriche, aggregazioni e grafici | QA confronta i risultati con esempi calcolati a mano |
| Frontend e UX | Pagine e flussi da telefono e desktop | Project Lead verifica la giocabilità |
| QA e dominio F1 | Scenari di gara, correzioni, regressioni | Project Lead verifica la copertura |
| AI Adoption Lead | Individua attriti e propone miglioramenti | Il proprietario approva gli esperimenti |

Gli specialisti riferiscono al Project Lead. Incarichi indipendenti in parallelo quando gli input sono definiti. Una responsabilità principale per ticket, revisione incrociata sulle scelte a rischio. Aggiornamento a ogni traguardo e in caso di blocco. UI e dettagli ordinari delegati. Discutere prima le scelte difficili da invertire su schema, metriche, esposizione web e costi.

### Decisioni tecniche

**Stack raccomandato dal team** — Django e PostgreSQL con pagine generate dal server. Login, amministrazione e accesso ai dati restano nella stessa applicazione. PostgreSQL richiede un servizio locale in più rispetto a SQLite, ma consente di provare da subito gli stessi vincoli e le stesse query previsti sul web. Gli esempi MySQL in [database_structure.md](database_structure.md) sono una bozza da tradurre in modelli e migrazioni. Nessuna installazione o migrazione eseguita.

**Proposta da discutere · Come correggere una classifica dopo una penalità**

La bozza conserva sia il totale per weekend sia quello per stagione. Se una penalità toglie due punti a un giocatore, aggiornare solo il weekend lascerebbe la classifica stagionale incoerente. Propongo di registrare il punteggio per coppia utente e sessione, con vincolo di unicità. Una rettifica ricalcola le righe della sessione e le sostituisce in una transazione. Una seconda elaborazione dello stesso risultato deve lasciare invariati i totali.

Per la classifica si sommano le righe della stagione per utente. Per il grafico si sommano prima i punti per weekend e poi si calcola la somma progressiva in ordine di gara. Questo comporta più calcoli in lettura. Misureremo le query prima di introdurre totali precalcolati.

**Grafici proposti** — Punti cumulati dopo ogni GP e precisione per posizione pronosticata. Per la precisione, 4 centri su 10 pronostici con risultato definitivo valgono il 40%. Se le occasioni erano 12, la partecipazione è 10/12. Nessun pronostico valutabile produce «nessun dato». Le rettifiche aggiornano entrambe le viste. Filtri personalizzati e grafici interattivi sono nella fase successiva.

### Stato e prossime decisioni

- Consultati separatamente AI Adoption Lead, architettura e visualizzazione. Nessun codice applicativo o test eseguito.
- La [board esistente](https://github.com/users/michele-try/projects/2/views/1) mostra due issue di `f1-with-friends`. Il repository attuale è `michele-try/formula-1-webapp`. [Backlog proposto](backlog.md) ancora locale.
- Primo passo proposto — Concordare un esempio di weekend con scadenze e punti. La bozza usa la pole e il podio, numeri vettura e una chiusura anticipata a Monaco. Confermare le regole prima di fissare lo schema.
- Riferimenti visivi segnalati dal proprietario, da analizzare nella fase dashboard — [Formula Insights](https://formula-insights.com/) e [canale YouTube](https://www.youtube.com/@FormulaInsights).

Per ogni prossimo aggiornamento registrare ticket, decisione, motivo, alternativa, verifica svolta e dubbi aperti. Approfondire una scelta tecnica alla volta, dando priorità a database e analisi dati.
