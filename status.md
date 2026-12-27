# Stato corrente

## 27 dicembre 2026 · Pull request e aggiornamento automatico

Branch → pull request con test → merge su `main` → il server si aggiorna entro circa due minuti. Il 27bis è nel branch locale `feature/regole-27bis`. Script manuali in `utils/`. [Rapporto di stato](docs/status_report.md).

## 27 dicembre 2026 · Sito sul server Hetzner

`https://formula1wfriends.com/` gira sul server con avvio automatico e backup giornaliero; il database vero è quello del server. [Rapporto di stato](docs/status_report.md).

## 27 dicembre 2026 · Regole 2027 aggiornate, 27bis e migliori punteggi

2027 con podio 2/3/4 e bonus 6; regole 27bis con guadagno massimo 10 e senza distinzione per le penalità; riquadro «Migliori punteggi» in Classifica. Migrazione 0013. Bonus podio diviso 2-2-2 tra i piloti nelle statistiche. [Rapporto di stato](docs/status_report.md).

## 26 dicembre 2026 · Regolamento 2027

Nuove regole con guadagni di posizione, ufficiali per la stagione 2027. Dopo ogni gara Ada pubblica il risultato e scarica la griglia, che ora determina una parte dei punti. Migrazione 0012. [Rapporto di stato](docs/status_report.md).

## 26 dicembre 2026 · Griglia di partenza

Griglia in ogni GP dopo la chiusura della pole, con pulsante per Ada e 46 griglie storiche caricate. Migrazione 0011 installata con backup. Abu Dhabi 2026 resta annullato: mancano i pronostici. [Rapporto di stato](docs/status_report.md).

## 26 dicembre 2026 · Previsto e reale, assi da zero e menu dei piloti

Curve e barre partono da zero, menu con i soli piloti da podio, colore e sigla. Nessuna migrazione. Punto (0,0) confermato dal proprietario. [Rapporto di stato](docs/status_report.md).

## 24 dicembre 2026 · Previsto e reale, uscita ed eliminazione delle leghe

Due grafici per pilota in Statistiche; uscita, eliminazione e menu «Gestione leghe» in Il mio account. Nessuna migrazione. [Rapporto di stato](docs/status_report.md).

## 24 dicembre 2026 · Più leghe e tre selettori comuni

Creazione, ricerca, richiesta di ingresso e rinomina delle leghe da Il mio account, massimo 5 per utente, voti separati per lega. Selettori stagione, regole e lega in ogni pagina; le regole valgono anche nei Gran Premi. Nessuna migrazione. [Rapporto di stato](docs/status_report.md).

## 24 dicembre 2026 · Gestore della lega, regole per stagione e potenziale per scelta

Michele gestisce gli iscritti alla lega da Il mio account; ada resta gestore dei Gran Premi. Riquadro delle regole e punti seguono la stagione. Istogramma del potenziale con Totali, Per scelta e Tick. Migrazione 0010. [Rapporto di stato](docs/status_report.md).

## 23 dicembre 2026 · Menu piloti, confronto e chiusura di prova

Menu piloti con colore squadra e cognome in grassetto anche in `compile_test`; confronto della precisione sempre rosso (tu) e blu tratteggiato (avversario); pulsante di Ada «Chiudi tra 1 minuto» nelle stagioni di prova. [Rapporto di stato](docs/status_report.md).

## 23 dicembre 2026 · Riapertura automatica del tunnel

Lo script del tunnel apre da solo un tunnel nuovo se il link non è raggiungibile entro il tempo di prova (90 s, `--prova-link`), poi serve sul primo che funziona. Si ferma dopo tre tentativi falliti o al primo HTTP 429, mostrando l'ora in cui riprovare. Arresto ordinato verificato con processi veri. Nessuno dei sette tunnel reali di collaudo è diventato raggiungibile, poi HTTP 429. [Rapporto di stato](docs/status_report.md).

## 23 dicembre 2026 · Guida al database e piano dei job

Nuova guida [Come controllare il database](docs/how_to_control_the_database.md), con laboratorio su `compile_test` e piano dei job automatici, non ancora implementati. Blocchi Python eseguiti in ordine su una copia del gruppo. Risultati 2026 confrontati con Jolpica: 88 posizioni su 88. Quattro decisioni attese dal proprietario, elencate nella guida. [Rapporto di stato](docs/status_report.md).

## 23 dicembre 2026 · Iscrizioni per stagione

Migrazione 0009 installata sul database del gruppo con backup e integrità verificata. 2027 e compile_test hanno solo il gestore iscritto, gli storici mantengono i partecipanti. Banner e profilo consentono iscrizione, ritiro (DNF) e rientro. Voti conservati e segretezza verificata. Backend, Data Science, Frontend e QA reali. Django check e suite finale isolata di 286 test OK. Guida [serving Django](docs/how_django_serves.md) pronta. [Rapporto di stato](docs/status_report.md).

## 23 dicembre 2026 · Storico 2025 e regolamenti per stagione

Storico 2025 unito al gruppo (24 GP, sei giocatori, 285 pronostici, 570 scelte, 144 confronti punti OK). Backup privato, righe esistenti preservate e integrità verificata. Selettori delle regole in Classifica, Statistiche e I miei piloti, calcoli alternativi in lettura e non partecipanti esclusi. Backend, Data Science, Frontend e QA reali. Django check, nessuna migrazione mancante e suite di 277 test isolati OK. [Rapporto di stato](docs/status_report.md).

## 22 dicembre 2026 · Gestione utenti da riga di comando

`utils/run_read_database.py` con i comandi `read_database`, `list_users` e `recover_user_password` (`--reset` per una nuova password). Test del QA reale su database sintetici; reset mai eseguito sul gruppo. [Rapporto di stato](docs/status_report.md).

## 22 dicembre 2026 · Finestre informative nei grafici e colore della media

Finestra in stile Plotly nell'istogramma del potenziale e nei punti cumulati, al posto della barra informativa. Media del gruppo in una tinta più scura e leggermente diversa dalla squadra, contrasto minimo 2:1. Data Science, Frontend e QA reali. Django check, 263 test isolati e 5 test Chromium OK; resa controllata su copia del gruppo a 375 e 1340 px. Da provare su un telefono reale. [Rapporto di stato](docs/status_report.md).

## 22 dicembre 2026 · Media del gruppo e valore personale nel grafico

Istogramma del potenziale con modalità Punti/Tick, media del gruppo in tinta più chiara della squadra (stessa larghezza della barra) e tacca nera personale. Frontend e QA reali hanno completato il lavoro avviato in Codex. Django check, suite di 260 test isolati e 4 test Chromium OK; resa controllata su copia del gruppo a 375 e 1340 px. [Rapporto di stato](docs/status_report.md).

## 22 dicembre 2026 · Correzioni al grafico e tick persi

Istogramma ridisegnato con rettangoli SVG espliciti, allineamento delle due schede piloti, titolo Migliori amici e modalità Punti/Tick nella seconda tabella personale. Perdite positive in ordine decrescente, totali stagionali. Data Science, Frontend e QA reali. Misurate le barre e l'allineamento Chromium a 375/821/900/1340 px; copia del gruppo 2026 verificata (308 punti e 176 tick potenziali); orologio dei test UI reso deterministico dopo due errori intermittenti. Django check e suite finale seriale di 259 test isolati OK; database del gruppo intatto. [Rapporto di stato](docs/status_report.md).

## 22 dicembre 2026 · Punti potenziali e persi

Cambio stagione immediato, sette guide a scomparsa individuali, istogramma verticale dei punti potenziali senza bonus e seconda tabella personale dei punti persi. Data Science, Frontend e QA reali hanno collaborato. Confronto su copia del gruppo (2026: 25 piloti, 308 punti potenziali, differenze personali corrette per tutti gli iscritti), traduzioni IT/EN, Chromium 375/1340 px, Django check e 258 test isolati OK. Il proprietario prosegue il collaudo locale. [Rapporto di stato](docs/status_report.md).

## 22 dicembre 2026 · Affidabilità del tunnel rapido

Backend e QA indipendenti hanno migliorato la verifica HTTPS, aggiunto fallback DNS pubblico e monitoraggio continuo sullo stesso indirizzo. Django check e suite finale di 256 test isolati OK. Il nuovo tunnel reale di collaudo è rimasto in attesa di DNS/HTTPS per 200 secondi, senza conferma HTTPS. NXDOMAIN anche dal resolver pubblico Cloudflare. Prova terminata ordinatamente, database del gruppo intatto. Per maggiore affidabilità resta da valutare con il proprietario l'uso di un dominio su tunnel nominato. [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Reset di compile_test

Il pulsante di Ada ora elimina pronostici, risultati e punteggi e riapre i GP, mantenendo stagione, calendario, sessioni e anagrafiche. Il DB reale non conteneva `compile_test` come indicato dal report precedente: dopo un backup privato il Lead ha ricreato i cinque GP e azzerato la stagione. Verificati 10 voti aperti, 220 iscrizioni sessione-pilota, zero pronostici e risultati. Django check e suite completa: 245 test OK. Dettagli in [docs/status_report.md](docs/status_report.md).

## 21 dicembre 2026 · Dashboard più compatta

Barre Hit rate relative al massimo osservato; etichette media, Hit rate e precisione semplificate. Definizioni raccolte nel menu «Come leggere le statistiche». 33 test analytics, Chromium mobile/desktop e suite finale di 245 test OK; verifica copia reale e aggiornamento tunnel esistente, login/CSS HTTPS 200. [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Hit rate fino al 200%

Denominatore confermato dal proprietario: scelte valutate. Tick bonus aggiuntivo, massimo 200%. Entrambe le statistiche aggiornate; 32 test analytics, Chromium mobile/desktop e suite finale di 244 test OK. Formula e classifica verificate su copia privata, tunnel esistente aggiornato (HTTPS 200). [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Hit rate in Migliori amici

Terzo selettore anche in Migliori amici con tasso per coppia, numero di scelte e tick/occasioni. Test analytics, Chromium e suite di 244 test superati, verificata copia privata e aggiornato tunnel già aperto (HTTPS 200). [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Chiarimento Hit rate

Confermato dal proprietario: 1 tick per centro e al massimo 1 tick bonus per scelta, anche in un weekend perfetto. Denominatore massimo 2 occasioni per scelta, punti invariati. 32 test analytics e suite di 244 test superati, verifiche su copia reale e aggiornamento del tunnel esistente con HTTPS 200. [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Hit rate e cancellazione di prova

Aggiunta la cancellazione atomica delle stagioni di prova da Gestione GP, riservata al gestore e con conferma; nessuna stagione cancellata sul gruppo. Hit rate normalizzato tick/occasioni e bonus weekend 2+1+1+1 nelle statistiche per pilota, totali giocatori invariati. Quattro specialisti effettivi `gpt-6.2-sol`; prove Chromium, QA indipendente e suite di 244 test OK. Copia reale verificata, tunnel esistente aggiornato senza cambiare URL, login HTTPS 200. Definizione del denominatore e perimetro cancellazione adottati in attesa di conferma. [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Riscontro compile_test e tunnel

Menu nativi dei piloti in `compile_test` per aggirare il problema di apertura sul dispositivo del proprietario. Prova indipendente Chromium mobile/desktop OK. Il tunnel già aperto ha recuperato la risoluzione DNS locale, login e JavaScript aggiornato verificati via HTTPS 200. Nessun intervento sul database. Il proprietario ha confermato apertura del menu e salvataggio dopo l’aggiornamento. Django check, 242 test e regressione Chromium permanente superati. [Rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Collaudo compile_test

Stagione `compile_test` installata nel database gruppo, con cinque GP, griglia 2027 e dieci votazioni aperte fino alla decisione di Ada. Backup verificato e record originali preservati. Modelli specialistici più piccoli per architettura e QA, tre test indipendenti superati. Check, 41 test mirati e suite finale di 242 test OK; prova Django con configurazione HTTPS/CSRF del tunnel su copia privata OK. Prossimo passo: avviare il tunnel dal PC e provare il gioco con gli amici. Dettagli nel [rapporto di stato](docs/status_report.md).

## 21 dicembre 2026 · Completamento MVP

Consegnati italiano/inglese con bandiere, nome utente fisso, cambio password e recupero amministrativo, tunnel rapido con verifica connessione e DNS e istruzioni nel README. Il Lead ha integrato frontend, backend e QA reali in parallelo. Verifiche: Django check, nessuna migrazione da creare, 236 test seriali e 43 test mirati successivi superati, collaudi Chromium a 375/1340 px e collaudo HTTPS pubblico riuscito dopo propagazione DNS su database sintetico. Tunnel fermato, database reale intatto. Prossimo passo: prova con gli amici da un telefono fisico e poi decisione sull’hosting stabile. Modelli assegnati, motivazioni ed evidenze nel [rapporto di stato](docs/status_report.md) e nel [report del traguardo](reports/2026-12-21-mvp-lingua-accesso.md).

## 20 dicembre 2026 · Ripresa in Claude Code

Il Lead ha ripreso il progetto in Claude Code. La conversazione condivisa su ChatGPT non è leggibile da client automatico; la ripresa usa i documenti del repository. Sono stati aggiunti i ruoli Claude in `.claude/agents/`, che rimandano alle schede `.agents/`. Le prove rieseguite sono `check` e 19 test superati, con server demo attivo. Non sono stati avviati specialisti in questa sessione. Dettagli nel [report](reports/2026-12-20-ripresa-claude-code.md).

**Decisioni del proprietario (20/12):** voto sul pilota scelto con avviso e nessun trasferimento automatico; sessione senza esito annullata e senza bonus combinato; parità con gradino superiore condiviso (1, 1, 3, già implementato). Registrate in [docs/game_rules.md](docs/game_rules.md). L'accesso web serve prima del primo GP 2027.

**Consegnato e verificato dal Lead (74 test OK):** sostituzioni e sessioni annullate (backend), statistiche (data-science), revisione indipendente con 23 scenari e nessun bug (qa-f1), interfaccia su telefono e desktop (frontend-ux), accesso via tunnel rapido con database `gruppo.sqlite3` e comando `giocatori` (backend). Dettagli nel [report](reports/2026-12-20-sostituzioni-annullamenti.md). Confermato dal proprietario: il voto su un pilota non partecipante conta come errore.

**Decisioni attese dal proprietario:** annullamento di una sessione prima della chiusura; "annulla sostituzione"; chi ha aggiunto `openpyxl` e creato `gruppo.sqlite3` alle 17:27–17:30.

**Riscontro grafico del proprietario (20/12):** sei punti realizzati da `database-architect`, `frontend-ux` e `data-science`, con revisione indipendente di `qa-f1` sulla segretezza: nessuna fuga. Regola unica sui voti validi (`counted_revisions`). Suite con 109 test OK, verificata dal Lead. Dettagli nel [report](reports/2026-12-20-grafica-proprietario.md). I database locali sono alla migrazione 0003 e richiedono `migrate` prima dell'uso.

**Risposte del proprietario (20/12 sera):** lucchetto sul proprio podio va bene; togliere "(tu)" dalla dashboard con nome in grassetto; Migliori amici senza chi non ha scelte valutate; annullamento prima della chiusura e "annulla sostituzione" approvati; `openpyxl` e `gruppo.sqlite3` sono del proprietario (gruppo con tre account reali, da non toccare). Demo rigenerata alle 19:45 (backup `demo-backup-20261220-1945.sqlite3`), server su 8000 con `demo.sqlite3`. README con la sezione "Quale database usare".

**Completato e verificato dal Lead (145 test OK):** `storico-2026.sqlite3` (9 amici più ada, 24 GP, 251 totali coincidenti col foglio), griglia 2026 completa con colori OpenF1 anche nella demo, "(tu)" tolto dalla dashboard, annullamento anticipato e annulla sostituzione con revisione QA (39 scenari A2) e revisione visiva. [Report](reports/2026-12-20-storico-2026.md).

**Risposte del proprietario (20/12, 21:00):** nascondere ada dai grafici; il foglio è la fonte principale del calendario storico (gare non disputate per la guerra = annullate); Bahrain e Kuala Lumpur confermati per ora, il proprietario chiederà a chi ha fatto il foglio; colori Cadillac e Haas confermati. Demo rigenerata con griglia completa (22 piloti, 11 squadre; backup `demo-backup-20261220-2058.sqlite3`). Ambiente Poetry ricreato con Python 3.13.14 (pyenv), vincolo `>=3.11,<3.14`, pandas nel gruppo `analisi`; 145 test e test browser OK, `database_2026_test/tmp.py` eseguito.

**Completato e verificato dal Lead (195 test OK):** storico 2026 con il foglio come fonte; statistiche con palette stabile, legenda interattiva, vista "Per scelta", medaglie e colonne ordinabili, versus nella precisione; riga personale nei pronostici della lega; tracciati reali e bandiere per tutti i GP. Revisioni QA indipendenti senza difetti. [Report](reports/2026-12-20-storico-2026.md). Credenziali dello storico consegnate al proprietario.

**Decisioni del proprietario:** il Versus confronta esclusivamente dati pubblici; le occasioni di partecipazione sono conteggiate dall'inizio della stagione anche per chi si iscrive a metà stagione.

**Completato e verificato dal Lead (209 test OK):** comando `stagione_2027` con calendario ufficiale e griglia iniziale, correzioni di cognomi e colori in Gestione GP, pagina calendario vuoto, tracciato reale di Monza nel login, Versus con scelte pubbliche e partecipazione da inizio stagione. Revisione QA indipendente e collaudo Chromium superati. Importazione sul database della partita vera ancora da eseguire su indicazione del proprietario. Dettagli nel [report di stato](docs/status_report.md). Rimane la prova reale del tunnel da telefono a cura del proprietario.

**Completato e installato (226 test OK):** selettore 2026/2027, slider persistente, Ada fuori dai pronostici se non vota, pagina account con modifica permanente di nome utente e password. Su autorizzazione del proprietario `gruppo.sqlite3` è stato aggiornato con le due stagioni (48 GP, 356 pronostici storici, 775 punti verificati), nove giocatori attivi e Ada unico gestore. Backup del gruppo originale verificato e conservato in `.local/`; database sorgente storico intatto. Tre collaudi Chromium superati, integrità SQLite confermata dopo la sostituzione. Server fermo. Dettagli nel [report di stato](docs/status_report.md).

**Accesso web:** il proprietario sceglie un tunnel Cloudflare verso il proprio PC (accesso disponibile solo a PC acceso). Il survey 2027 è fuori perimetro per ora. Il tunnel temporaneo dell'anteprima telefono è stato fermato il 20/12 alle 17:16. Scelto il tunnel rapido (indirizzo `trycloudflare.com` che cambia a ogni avvio). Il calendario 2027 è stato caricato nella partita vera; il server è fermo dopo l'integrazione.

## Demo locale pronta per la prova del proprietario

Avviata da Ubuntu 22.04 su `127.0.0.1:8000` con un database dedicato. Il proprietario può entrare con i due account del [README](README.md) e giocare Monza e Monaco. Il Lead ha verificato l'accesso anche da Windows, i controlli Django, i 19 test e il percorso completo in Chromium su desktop e telefono simulato. Il test di layout ora attende il caricamento dei fogli di stile. Prove e risultati sono nel [report di collaudo](reports/collaudo_demo_locale.md).

Il Lead ha avviato tre incarichi separati per backend, frontend e QA. Le prove riportate sopra sono quelle eseguite dal Lead. Il prossimo passo di prodotto è raccogliere il riscontro del proprietario sulla partita e decidere a chi attribuire una scelta in caso di sostituzione del pilota. La rosa della demo è fissa.

## Ripresa richiesta dal proprietario

Obiettivo attivo: completare una versione locale dell'app che il proprietario possa provare, mantenendo le scelte già approvate. Riprendere leggendo AGENTS.md, BRIEF.md, TEAM.md, il backlog, il regolamento e le metriche. Verificare lo stato reale del codice e della demo, eseguire `poetry run python manage.py check` e `poetry run python manage.py test` con database isolato, assegnare agli specialisti reali gli interventi necessari e integrare i risultati. Verificare il percorso di avvio e documentare istruzioni, credenziali dimostrative e limiti. Non inventare regole: sottoporre al proprietario le decisioni sostanziali ancora aperte, proseguendo sugli aspetti indipendenti. Registrare verifiche, consegne e prossimo passo in questo file e in reports/.

Verifica preliminare: `poetry run python manage.py check` superato e `poetry run python manage.py test` superato con 19 test e database di test creato e distrutto da Django. Non sostituisce il collaudo manuale della demo.

La ripartenza automatica dopo il rinnovo del limite non è stata verificata né configurata; un file di stato da solo non avvia una sessione.

## 20 dicembre 2026 · Ripristino del team

Il proprietario ha richiesto di riallineare il team alla skill locale e mantenere le decisioni già prese. Il Lead ha predisposto un brief persistente, un protocollo e un modello di handover; i ruoli disponibili non equivalgono a agenti attivi. La skill locale non impone nomi di file o modelli specifici: questi documenti rispondono alla richiesta del proprietario di rendere il processo verificabile.

Il repository contiene un'app Django con modelli, migrazione, servizi, viste, template e test; il README descrive una demo. La loro presenza non prova il funzionamento: lo stato storico e le prove precedenti sono in [docs/status_report.md](docs/status_report.md). Il backlog e le decisioni esistenti sono conservati.

**Prossimo passo di prodotto:** verificare il comportamento effettivo e la questione aperta della sostituzione del pilota prima di cambiare le regole o lo schema. Per ogni incarico seguire [TEAM.md](TEAM.md) e registrare la consegna.
