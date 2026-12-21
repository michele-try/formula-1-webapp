# Stato corrente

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
