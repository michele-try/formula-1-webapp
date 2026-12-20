# Formula 1 tra amici · Stato del progetto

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
