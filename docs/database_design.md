# Schema ER proposto · F1 tra amici

**Stato** — Proposta per la revisione di [B2](https://github.com/michele-try/formula-1-webapp/issues/6). Modello logico per Django e PostgreSQL. Il [documento originale](database_structure.md) rimane come riferimento. Le tabelle tecniche del framework sono escluse dal conteggio.

![Entità, chiavi e relazioni](schema_er.png)

Per leggere il diagramma, parti da **predictions**. Ogni riga risponde a due domande. Chi gioca? L’iscritto identificato da `membership_id`. Su cosa vota? La sessione identificata da `session_id`. Un iscritto ha al massimo un pronostico per sessione, anche quando lo modifica molte volte.

Le frecce vanno dal genitore alle righe che lo referenziano. N indica zero o più righe. Un pronostico ha zero o un punteggio. Il tratteggio viola indica un calcolo. Una finestra pubblicata serve una o due sessioni dello stesso GP. La figura mostra i campi principali.

<details>
<summary>Relazioni modificabili in Mermaid</summary>

```mermaid
erDiagram
    seasons ||--o{ weekends : comprende
    weekends ||--o{ sessions : ospita
    voting_windows ||--o{ sessions : regola
    sessions ||--o{ session_entries : ammette
    drivers ||--o{ session_entries : partecipa
    teams ||--o{ session_entries : schiera
    sessions ||--o{ result_versions : pubblica
    result_versions ||--o{ session_results : contiene
    session_entries ||--o{ session_results : ottiene
    users ||--o{ memberships : possiede
    leagues ||--o{ memberships : include
    memberships ||--o{ predictions : formula
    sessions ||--o{ predictions : riceve
    predictions ||--|{ revisions : conserva
    revisions ||--|{ picks : contiene
    session_entries ||--o{ picks : selezionato
    predictions ||--o| session_scores : produce
```

</details>

## Dalle 10 tabelle iniziali alle 16 proposte

| Documento originale | Proposta | Motivo e costo |
|---|---|---|
| `seasons`, `weekends` | Conservate. Aggiungere `round_no` univoco nella stagione. | Un riferimento stabile al turno semplifica calendario e import. Per le curve cumulative usare la data effettiva di gara e il turno come spareggio. |
| `sessions.race_id`, `starts_at` | Rinominare la relazione `weekend_id`. Aggiungere `voting_windows`. | Ora sportiva, inizio del giro di formazione e chiusura del voto possono differire. Il calendario dovrà configurare le finestre. |
| `drivers` ricreati ogni anno e `teams` | Conservare il pilota tra stagioni. Nuova `session_entries` con scuderia, numero e stato per sessione. | Una sostituzione o un cambio di squadra non riscrive il passato. Vanno caricati i partecipanti prima di aprire il voto. I dati sul team principal non servono al gioco. |
| `session_results` per vettura | Conservare la tabella e collegarla a `session_entries` e `result_versions`. | Le rettifiche conservano la versione precedente. Serve scegliere una sola versione ufficiale per sessione. |
| `users` | Account Django, più `leagues` e `memberships`. | Un solo gruppo predefinito. Il costo è una relazione in più per risalire al giocatore. La chiave del voto rimane valida se in futuro lo stesso utente gioca in due gruppi. |
| `session_predictions.payload` JSON sovrascritto | `predictions`, `revisions`, `picks`. | Ogni salvataggio conserva ora e scelte. Due vincoli impediscono duplicati. La lettura completa richiede join, mentre conteggi e filtri per pilota lavorano su colonne indicizzabili. |
| `user_race_points`, `user_season_points` | Una sola `session_scores` e due aggregazioni. | Una rettifica aggiorna i punteggi del weekend. Le somme si calcolano in lettura. Misurare i tempi prima di materializzare le viste. |

Il saldo è **10 + 1 finestra + 1 iscrizione sportiva + 1 versione dei risultati + 2 tabelle del gruppo + 2 tabelle per il dettaglio del voto − 1 tabella dei totali = 16**.

## Confronto con la demo Django

I [15 modelli concreti](../game/models.py) e l’account Django coprono le **16 entità**. I [servizi](../game/services.py) salvano insieme le revisioni di Monaco e ricalcolano l’intero weekend nella transazione di pubblicazione. Restano differenze che incidono sullo storico.

| Nella demo | Rischio |
|---|---|
| La finestra registra la chiusura manuale. Mancano lo svelamento separato e la cronologia delle rettifiche. | Anticipare il limite a posteriori lascia corrente un voto tardivo. |
| L’iscrizione ha solo lo stato attivo e la sua cancellazione elimina a cascata voti e punti. | Si possono perdere i risultati passati e non si ricostruiscono le occasioni di voto durante l’iscrizione. |
| La partecipazione del pilota non ha uno stato. Il numero è univoco nella sessione. | Con lo stesso numero non si possono conservare titolare e sostituto. Cambiare pilota sulla riga esistente altererebbe i voti già espressi. |

La query SQL più avanti usa i nomi e i campi del progetto, inclusi `revealed_at`, `joined_at` e `left_at`, assenti nella demo.

**Prossimo controllo su PostgreSQL isolato** — Simulare due invii concorrenti a Monaco e una chiusura. Verificare che pole e podio correnti appartengano allo stesso `batch_id` e che un invio respinto lasci intatte entrambe le revisioni precedenti.

## Tre decisioni che cambiano il comportamento dell’app

### 1. Un podio è un insieme di posizioni nominate

Esempio inventato. Un amico seleziona NOR in P1 e LEC in P3. Conferma l’avviso e poi aggiunge VER in P2.

| Pronostico | Revisione | Corrente | Conferma parziale | Righe in picks |
|---|---|---|---|---|
| 42 | 101 | No | Sì | P1 → NOR, P3 → LEC |
| 42 | 102 | Sì | No | P1 → NOR, P2 → VER, P3 → LEC |

Nella prima revisione P2 è assente, P3 resta P3. La seconda contiene tutte le scelte correnti. Per la dashboard conta solo la revisione valida. Se la chiusura viene anticipata e la revisione 102 è tardiva, la 101 è recuperabile.

- `UNIQUE(revision_id, slot)` impedisce due scelte per P1. `UNIQUE(revision_id, entry_id)` impedisce di scegliere due volte lo stesso concorrente. `UNIQUE(session_id, driver_id)` rende il controllo valido per pilota. La pole è una sessione diversa.
- Il server ammette solo POLE in qualifica e P1, P2, P3 in gara. Un podio di una o due posizioni richiede conferma esplicita, anche via API. Propongo di trattare zero posizioni come assenza, senza cancellare un voto precedente.
- Un indice univoco parziale su `revisions(prediction_id) WHERE is_current` ammette al massimo una revisione corrente. La transazione di salvataggio protegge il cambio di versione. I dati delle vecchie scelte restano immutati.
- Per lo storico senza orario, `submitted_at` può essere nullo solo per un import riconoscibile. Usare un numero di revisione progressivo per pronostico. Gli orari ignoti restano fuori dagli istogrammi e i duplicati del foglio restano da verificare separatamente.

### 2. La finestra decide quando si può modificare e vedere un voto

| GP | Sessione votata | Finestra | Evento di chiusura |
|---|---|---|---|
| Ordinario | Qualifica | 10 | Inizio Q1 |
| Ordinario | Gara | 11 | Inizio giro di formazione |
| Monaco | Qualifica | 12 | Inizio Q1 |
| Monaco | Gara | 12 | Inizio Q1 |

A Monaco le due righe di `sessions` puntano alla stessa finestra. Si salvano insieme in una transazione con lo stesso `batch_id` e lo stesso istante. Il grafico degli anticipi conta una volta l’invio, anche con quattro scelte. Nessun confronto con il nome del circuito.

Tutti gli istanti sono UTC con fuso. Bloccare la finestra durante il salvataggio e verificare sul server apertura inclusa e limite escluso. Il limite è `effective_close_at` se verificato, altrimenti `closes_at`. Conservare il motivo, l’autore e l’ora delle correzioni nel registro amministrativo. Una fonte differita non può garantire il blocco all’istante reale.

La sola chiusura blocca le modifiche. `revealed_at` registra lo svelamento, normalmente contestuale alla chiusura. Se c’è un rinvio incerto, sospendere lo svelamento. Prima di tale istante solo l’autore legge il voto, anche in API, pannello admin, grafici e cache. Mai riaprire un sondaggio già svelato. Una rettifica successiva non può rendere nuovamente segreti i voti.

### 3. Ogni punteggio ha una sola origine

`session_scores.prediction_id` è sia chiave primaria sia chiave esterna. Il pronostico identifica già iscritto e sessione. Per un voto valutato ed errato si salva zero. Senza voto valido o con un risultato in attesa manca il punteggio. Per visualizzare chi è a zero si parte dalle iscrizioni e si usa una join esterna.

| Scenario indipendente | Qualifica | Gara base | Bonus podio | Bonus combinato | Totale |
|---|---:|---:|---:|---:|---:|
| Tutto esatto | 5 | 9 | 6 | 5 | 25 |
| Rettifica del Q3, podio ancora esatto | 0 | 9 | 6 | 0 | 15 |
| Rettifica della gara, rimangono pole, P1 e P2 | 5 | 5 | 0 | 0 | 10 |

Il bonus combinato è contabilizzato sulla gara. Una modifica alla pole richiede quindi di ricalcolare entrambe le sessioni del weekend. In una transazione selezionare la versione ufficiale, sostituire i punteggi coinvolti e rimuovere eventuali punteggi decaduti. Ripetere l’operazione deve lasciare invariati i totali.

## Dove si controllano le regole

| Livello | Responsabilità |
|---|---|
| PostgreSQL | Chiavi esterne, unicità nello schema, campi obbligatori, intervalli temporali validi, posizioni positive quando presenti, tempi Q3 positivi, componenti dei punti non negative. Indice parziale su `result_versions(session_id) WHERE status = 'official'`. |
| Servizio Django | Verifica iscrizione attiva, corrispondenza tra sessione del voto o del risultato e sessione del concorrente, scelta ammessa, conferma parziale, finestra condivisa solo nello stesso GP, segretezza e transazioni. Anche gli import passano da qui. Le sole FK semplici non garantiscono la coerenza tra sessioni. |
| Import e revisione | Chiave della fonte e versione per evitare doppie importazioni, ora della verifica e motivazione delle correzioni. Per la pole usare il miglior `best_q3_ms` valido della gara lunga, ignorando la griglia. Per la gara usare la classifica ufficiale corretta. Se il dato manca, tenere il risultato in attesa. |

Per l’MVP le scadenze sono comuni. Voti distinti per gruppo sono già rappresentabili. Se ogni lega dovesse fissare orari propri, servirebbe una relazione aggiuntiva tra gruppo, sessione e finestra. Non serve adesso. Il modello non conserva ogni giro di pista. Per ricostruire autonomamente una cancellazione occorrerebbero tempi giro per giro o una verifica esterna.

## Una query per controllare la classifica

Esempio per PostgreSQL con parametri posizionali. La somma parte da una riga di punteggio per pronostico. Unire direttamente le tre scelte del podio prima di sommare conterebbe tre volte i punti della gara.

```sql
WITH totals AS (
    SELECT p.membership_id,
           SUM(sc.base_points + sc.podium_bonus + sc.combined_bonus) AS points
    FROM session_scores sc
    JOIN predictions p ON p.id = sc.prediction_id
    JOIN sessions s ON s.id = p.session_id
    JOIN weekends w ON w.id = s.weekend_id
    JOIN memberships m ON m.id = p.membership_id
    JOIN voting_windows vw ON vw.id = s.window_id
    WHERE w.season_id = $1 AND m.league_id = $2
      AND vw.revealed_at IS NOT NULL AND vw.revealed_at <= CURRENT_TIMESTAMP
    GROUP BY p.membership_id
)
SELECT m.id, u.username, COALESCE(t.points, 0) AS points
FROM memberships m
JOIN users u ON u.id = m.user_id
LEFT JOIN totals t ON t.membership_id = m.id
WHERE m.league_id = $2
  AND m.joined_at <= $4 AND (m.left_at IS NULL OR m.left_at > $3)
ORDER BY points DESC, u.username;
```

`$1` identifica la stagione, `$2` il gruppo autorizzato, `$3` e `$4` il primo e l’ultimo istante della stagione considerata. L’ordine alfabetico stabilizza la visualizzazione dei pari punti. Il criterio sportivo di spareggio resta aperto.

| Vista | Unità di analisi |
|---|---|
| Cumulata | Sommare prima per iscritto e GP, poi progressivamente per data. Includere GP senza punti. |
| Precisione e partecipazione | Partire dalle posizioni offerte durante l’iscrizione. Dividere i centri per le sole scelte valutabili e le scelte per le occasioni disponibili. |
| Piloti più scelti | Una riga di `picks` della revisione valida per ogni posizione espressa. |
| Punti per pilota e Migliori amici | Calcolare i contributi per singola scelta, poi aggregare per pilota o per coppia iscritto–pilota. La [ripartizione proposta](analytics.md) è solo analitica. |
| Anticipo di voto | Una osservazione per iscritto e `batch_id` valido con ora nota. Sottrarre l’ora dell’invio dal limite effettivo. |

## Estensione futura: blocco volontario

**Fuori dall’MVP.** Nell’[epica Regolamento 2027](https://github.com/michele-try/formula-1-webapp/issues/23) il [ticket F1](https://github.com/michele-try/formula-1-webapp/issues/24) esplora un premio per il rischio preso prima delle qualifiche. I 5 punti sono un esempio da discutere. Il modello attuale resta invariato.

Un utente salva alle 14:00 e blocca alle 14:50, dieci minuti prima del Q1. Un altro salva alle 14:00 e mantiene la possibilità di cambiare fino a domenica. Anche se nessuno dei due modifica il voto, solo il primo ha rinunciato alla possibilità di farlo. Il campo `revisions.submitted_at` è uguale per entrambi.

Se il gruppo approva un blocco dell’intero podio, la soluzione più semplice è collegare un evento di blocco alla revisione esatta. Conservare l’ora del server, il riferimento alla qualifica dello stesso GP, il limite Q1 applicato e la versione della regola. Verificare che la revisione sia corrente e impedire nuovi salvataggi nella stessa transazione che registra il blocco. Se invece si possono bloccare le posizioni separatamente, occorre vincolare ciascuno slot del pronostico alla scelta originaria anche nelle revisioni successive.

Il blocco personale limita le modifiche del solo autore. La finestra comune continua a governare la segretezza dei voti. A Monaco il termine obbligatorio a Q1 non prova una scelta volontaria. La discussione deve esplicitare se il premio si applichi anche lì. Conservare le regole per stagione o GP per poter correggere un risultato passato senza applicargli un bonus introdotto in seguito.

## Questioni prima delle migrazioni

- **Sostituzioni.** Propongo di mantenere il voto sul pilota scelto e avvisare l’autore se cambia la lista prima del blocco. Evitare trasferimenti automatici al nuovo titolare della vettura.
- **Q3 assente o gara annullata.** Propongo di annullare la sola sessione senza esito e di escluderla dalla precisione. Nessun bonus combinato in assenza di una delle due prove.
- **Parità.** Propongo la stessa posizione in classifica a pari punti fino a una regola di spareggio esplicita.



## Regolamenti stagionali (23 dicembre 2026)

`Season.scoring_rules` identifica il regolamento ufficiale della stagione. La migrazione 0008 conserva il regolamento 2026 preesistente; lo storico importato del 2025 usa esplicitamente il proprio codice. I regolamenti sono definiti in `game/scoring.py`, condivisi dal servizio di ricalcolo e dai report. Le simulazioni dei report sono calcoli in lettura sugli stessi risultati e pronostici pubblici: `SessionScore` resta quello ufficiale. Per lo storico 2025 le finestre e gli invii non hanno orari noti, la stagione è archiviata e gli account sono riutilizzati identificando i partecipanti dalle righe storiche.

## Iscrizioni alla stagione (23 dicembre 2026)

`SeasonMembership` collega `Membership` e `Season` con unicità della coppia e attributo `active`. Una riga assente indica un giocatore mai iscritto, una riga inattiva indica un ritiro (DNF). Il legame dei pronostici con l'iscrizione alla lega resta stabile attraverso ritiro e reiscrizione. La migrazione 0009 ricostruisce le iscrizioni dalle previsioni esistenti e iscrive i gestori alle stagioni aperte. Le operazioni di voto, iscrizione e ritiro usano transazioni e acquisiscono il lock della stagione prima di quello del membro. Gli account mantengono accesso ai dati già pubblici. I comandi per nuove stagioni garantiscono l'iscrizione del gestore, mentre il comando demo iscrive i due giocatori dimostrativi.

## Gestore della lega e richieste (24 dicembre 2026)

`League.owner` indica il gestore della lega, un account protetto dalla cancellazione. È separato da `Membership.manager`, che identifica chi amministra i Gran Premi. `JoinRequest` registra una richiesta in attesa, unica per lega e account; accettarla o rifiutarla la elimina. L'accettazione crea o riattiva la `Membership` e non tocca mai `SeasonMembership`. La rimozione imposta `Membership.active` a falso e conserva pronostici, punti e iscrizioni alle stagioni. Le operazioni bloccano prima la lega e poi l'iscritto. La migrazione 0010 modifica solo lo schema: nelle leghe esistenti il gestore si assegna con `giocatori proprietario`.

Un utente ha una `Membership` per ogni lega, fino a 5 attive (`MAX_LEAGUES`). Pronostici e iscrizioni alle stagioni restano legati alla `Membership`, quindi separati per lega. La lega corrente è conservata nella sessione; ogni modulo inviato dichiara la propria, così due schede aperte su leghe diverse non si confondono. Creazione, accettazione e richiesta bloccano l'account per rispettare il limite anche con operazioni contemporanee.

L'uscita imposta `Membership.active=False`. L'eliminazione di una lega rimuove a cascata iscrizioni, pronostici, revisioni, scelte, punti e richieste. È rifiutata se la lega contiene un'iscrizione con `manager=True` o autrice di un `ResultVersion`, perché i risultati sono globali. Ordine dei blocchi: lega, stagioni, iscrizioni.

## Griglia di partenza (26 dicembre 2026)

`GridPosition` collega la sessione di gara, l'iscrizione del pilota e la posizione. Vincoli: una riga per iscrizione, posizione unica nella gara e almeno 1. Chi non ha un posto in griglia non ha una riga; i numeri mancanti restano vuoti. Che l'iscrizione appartenga alla stessa gara lo garantisce `game/grid.py`, l'unico punto di scrittura. L'eliminazione dell'iscrizione elimina la posizione, così annullare una sostituzione resta possibile. La griglia si sostituisce per intero in una transazione, mentre la rete si usa prima di aprirla. È un dato informativo: non entra in punteggi, risultati e statistiche. La migrazione 0011 aggiunge soltanto la tabella.

La migrazione 0012 aggiunge `GridPosition.qualifying`, la posizione in qualifica (vuota se la fonte non la dà), e `SessionScore.gain`, i punti di guadagno. Le righe esistenti ricevono valore vuoto e 0. Con regole che contano i guadagni, salvare una griglia diversa ricalcola i punti del weekend nella stessa transazione.
