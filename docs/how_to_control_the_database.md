# Come controllare il database di Formula 1 tra amici

Questa guida continua [Come Django serve il sito](how_django_serves.md). Lì una richiesta arrivava fino all'ORM; qui si parte dall'ORM. Le sezioni 1–8 sono un laboratorio su una copia del database, con la stagione `compile_test`. La sezione 9 è il piano dei job automatici, che **non sono ancora implementati**.

Risposte brevi alle tue domande:

| Domanda | Risposta |
|---|---|
| Come aggiungo un gran premio? | Si creano `Weekend`, due finestre, due sessioni e gli iscritti di ogni sessione, in una sola transazione (sezione 4). |
| Come aggiorno la classifica? | Non si aggiorna a mano: è calcolata a ogni apertura della pagina. Si pubblica o si corregge un **risultato** (sezione 5). |
| Come interroga il database la pagina statistiche? | `report()` fa 6 query e poi calcola tutto in Python (sezione 7). |
| L'apertura dei voti richiede un job? | No, è già un timer: il server confronta l'ora con la finestra a ogni richiesta (sezione 6). |

## 1. Preparare il laboratorio

Il database reale è `gruppo.sqlite3`. Creane una copia con l'API di backup di SQLite, sicura anche se il sito è acceso:

```bash
poetry run python -c "
import sqlite3
a = sqlite3.connect('file:gruppo.sqlite3?mode=ro', uri=True)
b = sqlite3.connect('.local/studio.sqlite3')
a.backup(b)"
```

Rieseguendo il comando la copia torna uguale all'originale: è il tuo tasto «ricomincia». `.local/` è fuori da Git. Apri la shell Django **sulla copia**:

```bash
env -u PGDATABASE DEMO_SQLITE_PATH="$PWD/.local/studio.sqlite3" poetry run python manage.py shell
```

Se dimentichi `DEMO_SQLITE_PATH`, Django apre `demo.sqlite3`. Perciò il primo blocco controlla dove sei:

```python
from django.db import connection, transaction
from django.db.models import Count, F, Sum
from django.utils import timezone
from datetime import timedelta
from game.models import *
from game import services
from game.analytics import report

print(connection.settings_dict['NAME'])
stagione = Season.objects.get(key='compile_test')
ada = Membership.objects.get(manager=True)
```

L'import esplicito di `game.models` serve davvero. La shell di Django 5.2 importa da sola i modelli, ma il nome `Session` esiste due volte e senza quella riga ottieni la sessione di login di Django, non la qualifica o la gara.

I blocchi Python vanno eseguiti in ordine. La riga vuota dopo ogni blocco rientrato serve alla shell per capire che è finito.

## 2. La mappa delle tabelle

Ogni classe in [`game/models.py`](../game/models.py) è una tabella: `Weekend` diventa `game_weekend`.

```mermaid
flowchart LR
  Season --> Weekend --> Session
  VotingWindow --> Session
  Session --> SessionEntry
  Driver --> SessionEntry
  Team --> SessionEntry
  Session --> Prediction --> Revision --> Pick
  SessionEntry --> Pick
  Session --> ResultVersion --> SessionResult
  SessionEntry --> SessionResult
  Prediction --> SessionScore
  Membership --> Prediction
  Membership --> SeasonMembership
  Season --> SeasonMembership
```

Tre idee bastano per orientarsi:

- **Si vota un iscritto, non un pilota.** `Pick` e `SessionResult` puntano a `SessionEntry`, cioè «questo pilota, con questa squadra, in questa sessione». Un cambio di squadra non riscrive il passato.
- **Niente viene sovrascritto.** Ogni modifica al voto crea una `Revision`; ogni rettifica crea una `ResultVersion`, e una sola è `official`.
- **`SessionScore` è un dato derivato.** Si può sempre ricostruire da voti e risultati.

## 3. Leggere: dall'ORM all'SQL

Il doppio underscore attraversa le relazioni. Un queryset interroga il database solo quando lo usi, e puoi sempre vedere l'SQL:

```python
gp = Weekend.objects.filter(season=stagione)
print(gp.query)
for w in gp:
    print(w.round_no, w.name, [s.kind for s in w.sessions.all()])

print(SessionEntry.objects.filter(session__weekend__season=stagione).count())
```

I cinque GP hanno due sessioni e 22 piloti ciascuna: 220 iscrizioni.

Se preferisci SQL puro, usa una connessione in sola lettura, che non può fare danni:

```python
import sqlite3
sola_lettura = sqlite3.connect(f"file:{connection.settings_dict['NAME']}?mode=ro", uri=True)
sql = 'SELECT id, year, key, archived FROM game_season'
for riga in sola_lettura.execute(sql):
    print(riga)

```

## 4. Aggiungere un gran premio

Non esiste una pagina per farlo: il pannello admin di Django non è collegato agli URL. Oggi i GP nascono dai comandi [`stagione_2027`](../game/management/commands/stagione_2027.py) e [`compile_test`](../game/management/commands/compile_test.py), oppure dalla shell. Aggiungiamo il sesto GP di prova, copiando i piloti dalla gara del GP 1:

```python
adesso = timezone.now()
griglia = SessionEntry.objects.filter(session__weekend__season=stagione, session__weekend__round_no=1, session__kind='race', status='active')
with transaction.atomic():
    gp6 = Weekend.objects.create(season=stagione, round_no=6, name='Compile GP 6', circuit='Monza')
    for kind, ore in (('pole', 24), ('race', 48)):
        finestra = VotingWindow.objects.create(opens_at=adesso, closes_at=adesso + timedelta(hours=ore))
        sessione = Session.objects.create(weekend=gp6, kind=kind, window=finestra)
        _ = SessionEntry.objects.bulk_create([SessionEntry(session=sessione, driver=e.driver, team=e.team, number=e.number) for e in griglia])

print(gp6.sessions.count(), SessionEntry.objects.filter(session__weekend=gp6).count())
```

- **`transaction.atomic()`** salva tutto o niente. Senza, un errore a metà lascerebbe un GP senza piloti.
- **`round_no`** è unico nella stagione: ripetere il blocco dà `IntegrityError`, non un doppione.
- **`closes_at`** attiva la chiusura automatica. Con `closes_at=None`, come nei primi cinque GP di prova, la votazione si chiude solo a mano.
- **Monaco** usa la stessa `VotingWindow` per entrambe le sessioni.
- **Orari veri**: usa datetime con fuso, per esempio `datetime(2027, 3, 13, 19, tzinfo=ZoneInfo('Asia/Bahrain'))`. Django salva in UTC.

Per una stagione intera è meglio un comando ripetibile come `stagione_2027`, che ha anche `--dry-run`.

## 5. Voto, risultato e classifica

Le scritture di gioco passano da [`game/services.py`](../game/services.py). Sono le stesse funzioni chiamate dal sito: controllano permessi, orari e piloti, e ricalcolano i punti.

Facciamo votare due giocatori. Devono prima iscriversi alla stagione:

```python
pole = gp6.sessions.get(kind='pole')
gara = gp6.sessions.get(kind='race')
p = list(pole.entries.order_by('pk')[:4])
g = list(gara.entries.order_by('pk')[:4])
uno, due = Membership.objects.filter(manager=False, active=True, historical_only=False).order_by('pk')[:2]
for giocatore in (uno, due):
    _ = services.join_season(giocatore, stagione.pk)

services.vote(uno, pole.window, {'pole': p[0].pk})
services.vote(uno, gara.window, {'P1': g[0].pk, 'P2': g[1].pk, 'P3': g[2].pk})
services.vote(due, pole.window, {'pole': p[1].pk})
services.vote(due, gara.window, {'P1': g[0].pk, 'P2': g[2].pk, 'P3': g[1].pk})
```

Ora chiudiamo in anticipo e pubblichiamo il risultato, come fa Ada dalla pagina del GP:

```python
services.close_window(ada, pole.window)
services.close_window(ada, gara.window)
services.publish(ada, pole, {'pole': p[0].pk})
services.publish(ada, gara, {'P1': g[0].pk, 'P2': g[1].pk, 'P3': g[2].pk})

def classifica():
    return {r['name']: r['total'] for r in report(ada, Season.objects.get(pk=stagione.pk))['ranking']}

def punti_salvati(chi):
    return sum(s.points for s in SessionScore.objects.filter(prediction__member=chi, prediction__session__weekend=gp6))

c = classifica()
print(c[uno.user.username], c[due.user.username])
```

Il risultato è `25 2`: il primo ha fatto il weekend perfetto, il secondo ha preso solo P1.

**Rettifica.** Per correggere si pubblica di nuovo. Mettiamo che il terzo venga squalificato e salga il quarto:

```python
services.publish(ada, gara, {'P1': g[0].pk, 'P2': g[1].pk, 'P3': g[3].pk})
c = classifica()
print(c[uno.user.username], c[due.user.username])
print(ResultVersion.objects.filter(session=gara).values_list('official', flat=True))
```

Ora è `10 2`, e la versione precedente resta nello storico come non ufficiale. Pubblicare due volte lo stesso risultato non cambia nulla: è importante per i job.

### Due letture degli stessi punti

| Dove | Da dove arrivano i punti |
|---|---|
| Classifica, Statistiche, I miei piloti | Ricalcolati al momento da voti e risultati |
| Pagina del GP | Letti da `SessionScore`, scritta da `recalculate()` |

`publish()` tiene allineate le due strade. Una modifica diretta alle tabelle no. Si vede cambiando il regolamento della stagione:

```python
_ = Season.objects.filter(pk=stagione.pk).update(scoring_rules='2025')
print(classifica()[uno.user.username], punti_salvati(uno))
services.recalculate(Weekend.objects.get(pk=gp6.pk))
print(classifica()[uno.user.username], punti_salvati(uno))
_ = Season.objects.filter(pk=stagione.pk).update(scoring_rules='2026')
services.recalculate(Weekend.objects.get(pk=gp6.pk))
```

Prima `11 10`, cioè due pagine in disaccordo; dopo `recalculate()` `11 11`.

**Regola pratica:** per voti, risultati, chiusure, annullamenti e sostituzioni usa sempre i servizi. Se proprio modifichi una tabella a mano, chiama poi `recalculate()` sul GP. `.update()` e `bulk_create()` saltano anche `save()`.

| Voglio… | Uso |
|---|---|
| Pubblicare o correggere un risultato | `services.publish(ada, sessione, scelte)` |
| Chiudere subito una votazione | `services.close_window(ada, finestra)` |
| Provare la chiusura automatica (solo stagioni di prova) | `services.schedule_close(ada, finestra)`: chiude tra un minuto |
| Annullare o ripristinare una sessione | `services.cancel_session(ada, sessione, cancelled=True)` |
| Sostituire un pilota | `services.replace_entry(ada, iscritto, {'driver': pk})` |
| Spostare una scadenza | `closes_at` sulla finestra; manca un servizio dedicato (sezione 9) |
| Azzerare voti e risultati di prova | `services.reset_season(ada, stagione.pk)` |

## 6. Le votazioni si aprono da sole

Non c'è nessun processo che «apre» la votazione. A ogni richiesta `VotingWindow.is_open_at()` verifica `apertura <= adesso < chiusura`:

```python
bahrain = Session.objects.get(weekend__season__year=2027, weekend__round_no=1, kind='pole').window
for quando in (bahrain.opens_at - timedelta(seconds=1), bahrain.opens_at, bahrain.closes_at):
    print(timezone.localtime(quando), bahrain.is_open_at(quando))

```

Le risposte sono `False`, `True`, `False`. Tutte le finestre 2027 sono già caricate, con apertura il giovedì alle 18:00. Se il server è spento all'ora di apertura non succede nulla di male: al riavvio il confronto dà il risultato giusto. Il controllo è ripetuto al salvataggio, quindi una pagina rimasta aperta non permette voti tardivi.

## 7. Aggregazioni e pagina delle statistiche

### Le tue aggregazioni

Il database può sommare da solo. `values()` decide i gruppi (`GROUP BY`), `annotate()` il calcolo. Questa è la classifica 2026:

```python
punti = F('base') + F('podium_bonus') + F('combined_bonus')
del_2026 = SessionScore.objects.filter(prediction__session__weekend__season__year=2026)
totali = del_2026.values('prediction__member__user__username').annotate(punti=Sum(punti)).order_by('-punti')
print(totali.query)
for riga in totali:
    print(riga)

```

Per i punti di ogni GP cambia solo il gruppo:

```python
for riga in del_2026.values('prediction__session__weekend__round_no').annotate(punti=Sum(punti), voti=Count('pk')).order_by('prediction__session__weekend__round_no'):
    print(riga)

```

Piloti più scelti. `counted_revisions()` tiene solo l'ultimo voto valido, altrimenti conteresti anche i ripensamenti:

```python
valide = services.counted_revisions().filter(prediction__session__weekend__season__year=2026)
scelte = Pick.objects.filter(revision__in=valide).values('entry__driver__short_name').annotate(voti=Count('pk')).order_by('-voti')
print(list(scelte[:5]))
```

Due trappole:

- **Somme gonfiate.** Un podio ha tre `Pick` ma un solo `SessionScore`. Se unisci le due tabelle e poi sommi, i punti della gara contano tre volte.
- **Voti segreti.** Nella shell vedi tutto, anche le votazioni aperte. In una pagina devi prima filtrare le sessioni chiuse.

La prima trappola, in numeri:

```python
giusto = del_2026.aggregate(t=Sum(punti))['t']
gonfiato = del_2026.filter(prediction__revisions__picks__isnull=False).aggregate(t=Sum(punti))['t']
print(giusto, gonfiato)
```

Sui dati attuali stampa `775 1861`: 775 è il totale vero.

### Che cosa succede aprendo `/dashboard/`

```mermaid
flowchart TD
  A["GET /dashboard/?stagione=2026"] --> B["views.dashboard"]
  B --> C["render_report"]
  C --> D["analytics.report(member, season)"]
  D --> E["6 query"]
  E --> F["Cicli Python: hit, bonus, tick, medie"]
  F --> G["Dizionario → dashboard.html"]
```

Django può registrare le query, così le vedi:

```python
from django.test.utils import CaptureQueriesContext
s2026 = Season.objects.get(year=2026)
with CaptureQueriesContext(connection) as registro:
    dati = report(ada, s2026)

print(len(registro))
for q in registro.captured_queries:
    print(q['sql'][:90])

print(sorted(dati))
```

| Query | Tabella principale | A che serve |
|---:|---|---|
| 1 | `Membership` | Giocatori e iscrizione alla stagione |
| 2 | `Session` | Calendario e finestre: quali sessioni sono chiuse |
| 3 | `SessionResult` | Risultati ufficiali |
| 4 | `Revision` | Ultimo voto valido di ogni giocatore |
| 5 | `Pick` | Piloti scelti, caricati tutti insieme (`prefetch_related`) |
| 6 | `SessionEntry` | Piloti, squadre e colori |

La vista aggiunge poche altre query per utente, lega e stagioni. I calcoli sono in Python perché bonus e hit rate dipendono da pole e podio insieme, e perché il selettore «Regole» ricalcola tutto senza toccare i punti ufficiali. Con i dati attuali non serve ottimizzare: sul PC `report()` del 2026 ha impiegato circa 0,2 secondi.

Per aggiungere una statistica: provala nella shell, portala in [`game/analytics.py`](../game/analytics.py), aggiungila al dizionario di `report()`, mostrala nel template e scrivi un test.

## 8. Cancellare e tornare indietro

Le chiavi esterne proteggono i voti. Con dei voti presenti, eliminare il GP fallisce:

```python
from django.db.models import ProtectedError
try:
    gp6.delete()
except ProtectedError:
    print('Protetto: ci sono voti o risultati')

```

Per rimuovere il GP di prova prima si azzera la stagione, poi si elimina il GP con le sue finestre, che altrimenti resterebbero orfane:

```python
services.reset_season(ada, stagione.pk)
finestre = list(VotingWindow.objects.filter(session__weekend=gp6).distinct())
with transaction.atomic():
    _ = gp6.delete()
    for finestra in finestre:
        _ = finestra.delete()

print(Weekend.objects.filter(season=stagione).count(), Prediction.objects.filter(session__weekend__season=stagione).count())
```

`reset_season` cancella **tutti** i voti e i risultati di `compile_test`, non solo quelli del GP 6. Rifiuta le stagioni vere. Le due iscrizioni alla stagione restano.

Modificare le **colonne** è un'altra cosa: si cambia `models.py`, poi `makemigrations` crea il file di migrazione e `migrate` lo applica. Prima provalo sulla copia.

Quando vorrai lavorare su `gruppo.sqlite3`: fai un backup con il comando della sezione 1 ma con un altro nome, prova sulla copia, poi esegui.

## 9. Piano dei job automatici

### Che cosa serve davvero

| Attività | Job? | Oggi | Proposta |
|---|---|---|---|
| Apertura e chiusura voti | No | Timer già attivo | Lasciare così |
| Orari e rinvii | Sì | Orari 2027 fissi nel codice | Confronto giornaliero con la fonte, avviso ad Ada |
| Lista piloti | Sì | Griglia iniziale copiata su tutti i GP | Confronto dopo l'ultima sessione utile, Ada conferma |
| Risultati e punti | Sì | Ada compila a mano | Automatico se due fonti concordano |
| Rettifiche | Sì | Ada ripubblica | Ricontrollo nei giorni successivi |
| Backup | Sì | Ogni notte e prima di ogni aggiornamento del server | Aggiungere una copia fuori dal server |

### Le fonti, già provate

Ho confrontato i risultati 2026 del nostro database con Jolpica: coincidono tutte le 88 posizioni (pole, P1, P2, P3) dei 22 GP con un risultato. Su OpenF1 ho provato solo Las Vegas e Qatar, anch'essi uguali.

| | [OpenF1](https://openf1.org/) | [Jolpica](https://github.com/jolpica/jolpica-f1) |
|---|---|---|
| Pole | `session_result`: tempi `[Q1, Q2, Q3]` | `qualifying`: campo `Q3` |
| Podio | `session_result`: `position` | `results`: `position` |
| Piloti della sessione | `drivers`, con sigla, numero, squadra e colore | Nessun elenco iscritti trovato |
| Gratis quando | Da 30 minuti dopo la fine della sessione | Ritardo non dichiarato |
| Limiti gratuiti | 3 richieste/s, 30/minuto | 4 richieste/s, 500/ora |
| Uso | Non commerciale | Non commerciale |

La prova ha fatto emergere quattro vincoli:

1. **Il numero del round non identifica il GP.** Nel 2026 il Bahrain è il round 4 da noi e il 16 su Jolpica, perché è stato spostato. Si abbina per data e ora.
2. **La data può slittare di un giorno.** Las Vegas si corre sabato sera, ma in UTC è domenica. Si confronta `closes_at`, non `event_date`.
3. **La pole è il miglior tempo valido in Q3**, non il primo in griglia, che può essere arretrato.
4. **Niente dati gratuiti in diretta.** OpenF1 è a pagamento da 30 minuti prima a 30 minuti dopo la sessione. La chiusura resta quindi legata all'orario previsto.

### Un weekend tipo: Bahrain 2027, ora di Vienna

| Quando | Che cosa succede |
|---|---|
| Ogni notte | Backup; controllo di date, orari e cancellazioni |
| Giovedì 11 marzo, 18:00 | Votazioni aperte dal timer |
| Sabato 13, almeno 30 minuti dopo le FP3 | Controllo piloti; ad Ada arrivano le differenze |
| Sabato 13, 17:00 | Il timer chiude la pole |
| Sabato 13, dalle 18:30 circa | Cerca il risultato della pole ogni 15 minuti; ricontrolla i piloti per la gara |
| Domenica 14, 16:00 | Il timer chiude il podio |
| Domenica 14, dalle 18:30 circa | Cerca il podio ogni 15 minuti, pubblica e ricalcola |
| Lunedì, martedì e domenica dopo | Ricontrollo di penalità e squalifiche |

### Regole dei tre job

**Piloti.** Le FP1 non vanno usate: spesso girano debuttanti che non corrono. Si guardano le FP3 o, nei weekend sprint, la gara sprint. Chi manca lì potrebbe comunque correre, quindi il job propone e Ada conferma con `replace_entry()`, su pole e gara separatamente. Un cambio definitivo va applicato anche ai GP seguenti. Un cambio annunciato prima del giovedì va ancora inserito da Ada, perché nessuna delle due fonti documenta un elenco anticipato.

**Risultati.** Il job cerca le sessioni chiuse, non annullate e senza risultato ufficiale:

- due fonti uguali → `publish()`, che ricalcola i punti;
- una fonte manca → riprova; dopo 24 ore avvisa Ada;
- fonti diverse, pilota sconosciuto o Q3 assente → non pubblica e avvisa Ada;
- un risultato inserito da Ada non viene **mai** sovrascritto, solo segnalato.

**Calendario.** Segnala le differenze senza applicarle. Anticipare o posticipare una scadenza cambia quali voti valgono.

### Come farli girare

Consiglio **comandi Django lanciati da un timer di sistema** (`systemd` o `cron`), per esempio `manage.py importa_risultati --dry-run`. Celery richiederebbe altri servizi da mantenere per pochi controlli a weekend. Un thread dentro il sito partirebbe una volta per ogni processo Gunicorn e morirebbe con lui.

Ogni comando dovrà:

1. chiedere al database che cosa manca, invece di fidarsi dell'ora di avvio: così recupera da solo dopo uno spegnimento;
2. scaricare i dati **prima** di aprire la transazione, perché su SQLite una scrittura aperta blocca i voti degli altri;
3. essere ripetibile senza effetti doppi e impedire due esecuzioni insieme;
4. lasciare un registro e avvisare se fallisce.

### Che cosa manca nel codice

| Lavoro | Perché |
|---|---|
| Campo `source` su `ResultVersion` | Distinguere Ada dal job. `author` è obbligatorio, ma un secondo gestore «robot» finirebbe in classifica. |
| Tabella `JobRun` | Ultima esecuzione, esito e differenze da mostrare ad Ada |
| Servizio per spostare le scadenze | Oggi non c'è controllo né traccia di chi le modifica |
| Client per le due fonti | Con timeout, cache e dati di prova per i test |
| Pagina «Da confermare» | Approvare cambi piloti e risultati dubbi |

### Ordine consigliato

1. **Risultati in `--dry-run`** sul 2026 già disputato: il job deve riprodurre i risultati noti senza scrivere.
2. **Pubblicazione su `compile_test`** con risposte finte: accordo, disaccordo, ritardo, rettifica, doppia esecuzione.
3. **Timer** dei job sul server; quello dei backup c'è già.
4. **Piloti e calendario**, con conferma di Ada.
5. **Pubblicazione automatica dal primo GP 2027**, dopo le prove dei punti 1 e 2.

### Decisioni per te

1. **Pubblicazione**: decisa, automatica. Ada può sempre correggere.
2. **Le rettifiche tardive cambiano la classifica da sole?** Consiglio di sì per sette giorni e solo sui risultati pubblicati dal job; dopo, decide Ada.
3. **Dove arrivano gli avvisi?** Email o Telegram; serve scegliere il canale.
4. **Server e database**: decisi, server Hetzner con SQLite.
5. **Che cosa salvare**: deciso, la classifica intera di ogni sessione (FP1, FP2, FP3, qualifica sprint, sprint, qualifica, gara) con i tempi migliori disponibili, non solo pole e podio. Schema da progettare.
