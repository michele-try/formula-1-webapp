# Come Django serve il sito Formula 1 tra amici

Questa guida segue il comando che usi sul PC, fino alla risposta HTML ricevuta dal browser. I nomi delle classi e dei metodi sono stati verificati nel codice sorgente di Django 5.2.20 e Python 3.13 installati nell'ambiente Poetry del progetto.

## Prima di tutto: l'idea

Questa parte non richiede conoscenze di sviluppo web. Le sezioni da 1 in poi riprendono gli stessi passaggi con i nomi precisi delle classi.

### Basterebbe un programma solo

Il browser non può chiamare una funzione Python né leggere il database. Può solo **spedire testo** a un programma in ascolto e mostrare il testo che riceve. Un bottone serve a far partire quel testo.

Immagina un bottone che chiede l'ultimo nome salvato in una tabella. Questo programma completo risponde a `http://127.0.0.1:9000/nome`:

```python
import socket, sqlite3

db = sqlite3.connect('nomi.sqlite3')
db.execute('CREATE TABLE IF NOT EXISTS nomi (id INTEGER PRIMARY KEY, nome TEXT)')
db.execute("INSERT INTO nomi (nome) VALUES ('ada'), ('michele')")
db.commit()

porta = socket.create_server(('127.0.0.1', 9000))
while True:
    conn, _ = porta.accept()                    # 1. aspetta un browser
    testo = conn.recv(4096).decode()            # 2. legge del testo
    if testo.startswith('GET /nome '):          # 3. capisce che cosa vuole
        nome = db.execute('SELECT nome FROM nomi ORDER BY id DESC LIMIT 1').fetchone()[0]  # 4. interroga il database
        conn.sendall(f'HTTP/1.1 200 OK\r\nContent-Length: {len(nome.encode())}\r\n\r\n{nome}'.encode())  # 5. risponde
    conn.close()
```

Django fa gli stessi cinque passi. Handler, resolver e middleware sono questi passi divisi in pezzi separati.

### GET: come si trasforma la richiesta

| Chi | Riceve | Produce |
|---|---|---|
| **Browser** | Il clic | Il testo `GET /nome HTTP/1.1\r\nHost: ...` |
| **Server** (`serve_forever`) | Una connessione | La affida a un **thread** e torna ad aspettare |
| **`WSGIRequestHandler`**, nel thread | Il testo | Un dizionario, `environ`: `{'REQUEST_METHOD': 'GET', 'PATH_INFO': '/nome', ...}` |
| **`WSGIHandler`**, l'ingresso di Django | Il dizionario | Un oggetto comodo: `request.method`, `request.path` |
| **Middleware** | `request` | La stessa `request`, con i controlli fatti e l'utente riconosciuto |
| **Resolver** | `/nome` | *Quale funzione* chiamare |
| **Vista**, la funzione scritta da noi | `request` | `HttpResponse('michele')` |
| **ORM**, chiamato dalla vista | `Nome.objects.order_by('-id').first()` | `SELECT ... ORDER BY id DESC LIMIT 1`, poi la riga trovata |

Al ritorno la risposta ridiventa testo e il browser la mostra. In Django scriveresti solo la vista, il suo indirizzo e il modello `Nome` che descrive la tabella:

```python
def ultimo_nome(request):
    return HttpResponse(Nome.objects.order_by('-id').first().nome)

urlpatterns = [path('nome', ultimo_nome)]
```

Il codice di `game` comincia quindi dalla vista. Ciò che viene prima è uguale per tutte le pagine.

### Perché dividere il programma in pezzi

| Pezzo | Problema che risolve |
|---|---|
| **Thread** | Il programma unico serve un browser alla volta. Se uno si connette e tace, gli altri aspettano. |
| **`WSGIRequestHandler`** | Le richieste vere hanno cookie, form e accenti, e possono arrivare a pezzi. |
| **Resolver** | Con 14 indirizzi servirebbero 14 `if`. [`config/urls.py`](../config/urls.py) è quella catena scritta come tabella. |
| **Middleware** | «Chi sei?» vale per quasi tutte le pagine: si scrive una volta sola. |
| **WSGI** | È un accordo, non un programma: il server passa un dizionario e l'applicazione restituisce la risposta. Così si cambia server senza toccare il gioco. |

### POST: salvare un pronostico

`GET` chiede di leggere. `POST` chiede di modificare e porta con sé dei dati. L'esempio è la pole di «Compile GP 1», registrata su una copia del database. L'HTML è abbreviato e i token sono accorciati.

**1. Il template, vuoto.** Sul disco, [`weekend.html`](../game/templates/game/weekend.html) è uno stampo. Le parti tra `{{ }}` sono valori da inserire, quelle tra `{% %}` sono istruzioni:

```django
<form method="post" action="{% url 'vote' group.window.pk %}">
  {% csrf_token %}
  <select name="{{ field.slot }}">
    <option value="">Scegli pilota</option>
    {% for entry in field.entries %}
      <option value="{{ entry.pk }}" {% if entry.pk == field.selected %}selected{% endif %}>
        {{ entry.driver.code }} · {{ entry.driver.short_name }}
      </option>
    {% endfor %}
  </select>
  {% if item.submitted_at %}<p>Salvato il {{ item.submitted_at }}</p>{% endif %}
  <button type="submit">{% if item.submitted_at %}Aggiorna{% else %}Salva{% endif %} pole</button>
</form>
```

**2. Il template riempito, prima del voto.** Il browser chiede `GET /gp/54/`. La vista legge il database e passa allo stampo i valori: finestra 105, 22 piloti, nessuna scelta. Il browser riceve soltanto questo:

```html
<form method="post" action="/vota/105/">
  <input type="hidden" name="csrfmiddlewaretoken" value="VORbsP...">
  <select name="pole">
    <option value="">Scegli pilota</option>
    <option value="2340">ALO · Alonso</option>
    <option value="2339">ANT · Antonelli</option>
    <!-- altri 20 piloti -->
  </select>
  <button type="submit">Salva pole</button>
</form>
```

Le istruzioni Django sono sparite: il ciclo `for` è diventato 22 righe e la riga «Salvato il» manca perché la condizione era falsa. `2339` non è il numero di gara: è la chiave di Antonelli nella tabella `SessionEntry` per questa sessione.

**3. Scegli Antonelli e premi «Salva pole».** Finché non premi, la scelta esiste solo nel browser. Al clic il browser legge il form: `method` gli dice *come* spedire, `action` *dove*, e ogni campo diventa `name=value`.

```http
POST /vota/105/ HTTP/1.1
Host: 127.0.0.1:8000
Cookie: sessionid=...; csrftoken=...
Content-Type: application/x-www-form-urlencoded
Content-Length: 94

csrfmiddlewaretoken=VORbsP...&pole=2339
```

La riga vuota separa le intestazioni dal **corpo**, cioè i dati. Una GET normalmente non ha corpo. Il nome «Antonelli» non viene spedito.

**4. La richiesta attraversa il server.**

| Chi | La richiesta adesso è |
|---|---|
| **`WSGIRequestHandler`** | `{'REQUEST_METHOD': 'POST', 'PATH_INFO': '/vota/105/', 'CONTENT_LENGTH': '94', 'wsgi.input': <corpo ancora da leggere>}` |
| **`WSGIHandler`** | Un oggetto `request` |
| **Middleware della sessione e di autenticazione** | `request.user`, ricavato dal cookie |
| **Middleware CSRF** | Invariata se il token è valido. Senza token la risposta è `403` e la vista non parte. |
| **Resolver** | Chiamata a `change_weekend` con `window_id=105`, `action='vote'` |
| **`request.POST`** | `{'csrfmiddlewaretoken': 'VORbsP...', 'pole': '2339'}` |
| **`services.vote()`** | Un giocatore, una finestra e un pilota verificati |

Il token CSRF dimostra che il form viene dal nostro sito: impedisce a un'altra pagina di votare usando il tuo cookie. Il giocatore viene dal cookie e non dal form, quindi nessuno può votare al posto di un altro cambiando un campo.

**5. Il servizio controlla e scrive.** `vote()` rifà tutti i controlli, perché chiunque può inviare un testo diverso da quello del form: iscrizione, votazione aperta, pilota iscritto alla sessione. Poi l'ORM produce, tra le altre, queste istruzioni:

```sql
BEGIN IMMEDIATE;
INSERT INTO game_prediction (member_id, session_id) VALUES (4, 107);
UPDATE game_revision SET current = 0 WHERE prediction_id = 673 AND current;
INSERT INTO game_revision (prediction_id, submitted_at, ...) VALUES (673, '2026-12-23 15:09:28', ...);
INSERT INTO game_pick (entry_id, slot, revision_id, ...) VALUES (2339, 'pole', 681, ...);
COMMIT;
```

`{'pole': '2339'}` è diventato tre righe collegate: *chi vota e su quale sessione*, *quando*, *che cosa*. Se un passaggio fallisce, non ne resta nessuna.

**6. La risposta non è una pagina, è un rinvio.**

```http
HTTP/1.1 302 Found
Location: /gp/54/
```

Il browser esegue da solo una nuova `GET /gp/54/`. Così, se ricarichi la pagina, ripeti una lettura e non il voto.

**7. Lo stesso template, riempito dopo il voto.** Lo stampo non è cambiato, sono cambiati i dati letti dal database:

```html
<p class="notice success">Pronostico salvato.</p>
<form method="post" action="/vota/105/">
  <input type="hidden" name="csrfmiddlewaretoken" value="ffl9IC...">
  <select name="pole">
    <option value="">Scegli pilota</option>
    <option value="2340">ALO · Alonso</option>
    <option value="2339" selected>ANT · Antonelli</option>
    <!-- altri 20 piloti -->
  </select>
  <p>Salvato il 23 Dic 16:09 CET</p>
  <button type="submit">Aggiorna pole</button>
</form>
```

| Dato letto | Prima | Dopo | Effetto nell'HTML |
|---|---|---|---|
| `field.selected` | `None` | `2339` | `selected` su Antonelli |
| `item.submitted_at` | `None` | 15:09 UTC | «Salvato il…», mostrato nell'ora locale |
| `item.submitted_at` | `None` | 15:09 UTC | «Salva» diventa «Aggiorna» |

Se invece il voto non è valido, per esempio perché la votazione è chiusa, la vista risponde `400` con la pagina e il messaggio di errore, senza rinvio e senza scrivere nulla.

```mermaid
sequenceDiagram
  participant B as Browser
  participant D as Django
  participant DB as Database
  B->>D: GET /gp/54/
  D->>DB: SELECT piloti e voto
  D-->>B: 200, form vuoto
  Note over B: scegli Antonelli e premi Salva
  B->>D: POST /vota/105/ con pole=2339
  D->>DB: INSERT del voto
  D-->>B: 302, vai a /gp/54/
  B->>D: GET /gp/54/
  D->>DB: SELECT piloti e voto
  D-->>B: 200, form con Antonelli
```

## 1. Avvio dal terminale

```bash
env -u PGDATABASE DEMO_SQLITE_PATH="$PWD/gruppo.sqlite3" DJANGO_DEBUG=1 poetry run python manage.py runserver 127.0.0.1:8000
```

La shell espande `$PWD` con la directory corrente. `env` esegue il comando con queste impostazioni di ambiente:

| Parte | Effetto |
|---|---|
| `-u PGDATABASE` | Rimuove la variabile PostgreSQL dall'ambiente del comando. |
| `DEMO_SQLITE_PATH=...` | Seleziona il database reale `gruppo.sqlite3`. |
| `DJANGO_DEBUG=1` | Abilita la modalità debug, compreso il servizio dei file statici durante lo sviluppo. |
| `poetry run python` | Usa l'interprete e le dipendenze nell'ambiente Poetry. |
| `manage.py runserver` | Richiede a Django di eseguire il comando di sviluppo `runserver`. |
| `127.0.0.1:8000` | Indirizzo di loopback e porta TCP su cui il server ascolta. |

Le variabili vengono lette in [`config/settings.py`](../config/settings.py). Il binding su `127.0.0.1` permette le connessioni dal PC stesso. Il browser può aprire `http://127.0.0.1:8000/`. Un eventuale tunnel eseguito sul medesimo PC può inoltrare richieste a quell'indirizzo.

## 2. Chi prende il controllo del programma?

Il punto di ingresso è [`manage.py`](../manage.py). La funzione `main()` imposta `DJANGO_SETTINGS_MODULE=config.settings` se la variabile non è già impostata. Poi esegue `django.core.management.execute_from_command_line(sys.argv)`.

Quella funzione crea una `ManagementUtility` e chiama `execute()`. La utility legge il nome del comando (`runserver`), inizializza Django con `django.setup()` e carica la classe `Command` corrispondente. `django.setup()` configura il registro delle app, importa i modelli e chiama i metodi `AppConfig.ready()`.

Nel nostro caso `django.contrib.staticfiles` è presente in `INSTALLED_APPS`. La classe effettivamente selezionata è `django.contrib.staticfiles.management.commands.runserver.Command`, sottoclasse di `django.core.management.commands.runserver.Command`. Il metodo `get_commands()` registra prima i comandi core e poi quelli delle app installate, permettendo a staticfiles di fornire la propria versione.

`BaseCommand.run_from_argv()` analizza le opzioni e chiama `execute()`. Il metodo `handle()` del comando runserver interpreta host e porta e chiama `run()`. Infine `inner_run()` esegue i controlli di sistema, verifica le migrazioni e prepara il gestore WSGI.

## 3. Il reload automatico e il loop del server

Con il tuo comando, l'autoreload è attivo. `Command.run()` chiama `django.utils.autoreload.run_with_reloader(self.inner_run, ...)`.

1. Il processo iniziale avvia un processo Python figlio con l'ambiente `RUN_MAIN=true` e ne attende l'uscita.
2. Il figlio usa `start_django()`, che crea un thread chiamato `django-main-thread` per `Command.inner_run()`. Il thread principale del figlio monitora i file con il reloader (normalmente `StatReloader`).
3. Se un file Python monitorato cambia, il figlio termina con codice 3 e il processo iniziale lo riavvia. Il codice applicativo viene caricato di nuovo.

Nel thread `django-main-thread`, `inner_run()` chiama `django.core.servers.basehttp.run()`. Lì trovi il punto che cercavi:

```python
httpd.set_app(wsgi_handler)
httpd.serve_forever()
```

`httpd` è un'istanza del server `django.core.servers.basehttp.WSGIServer`, che deriva da `wsgiref.simple_server.WSGIServer`. Di default Django costruisce dinamicamente una sottoclasse con `socketserver.ThreadingMixIn` per gestire connessioni concorrenti.

**Il loop di ascolto è `socketserver.BaseServer.serve_forever()`**, ereditato dalla classe server attraverso la gerarchia di Python. Il metodo registra il socket in un selettore I/O e attende che sia pronto alla lettura. Il codice della libreria standard ha questa struttura, semplificata:

```python
with _ServerSelector() as selector:
    selector.register(self, selectors.EVENT_READ)
    while not self.__shutdown_request:
        ready = selector.select(poll_interval)
        if self.__shutdown_request:
            break
        if ready:
            self._handle_request_noblock()
        self.service_actions()
```

Il `poll_interval` predefinito è 0,5 secondi per controllare anche la richiesta di shutdown. Un socket pronto può essere gestito immediatamente. Quando arriva una connessione, `_handle_request_noblock()` la accetta e chiama `process_request()`. Grazie a `ThreadingMixIn`, `process_request()` avvia un thread per la connessione. Il loop principale torna ad attendere altre connessioni.

```mermaid
flowchart TD
  A[Shell e Poetry] --> B[manage.py main]
  B --> C[ManagementUtility.execute]
  C --> D[staticfiles Command.run]
  D --> E[Processo supervisore autoreload]
  E --> F[Processo figlio]
  F --> G[Thread principale: monitora file]
  F --> H[django-main-thread: inner_run]
  H --> I[basehttp.run]
  I --> J[WSGIServer.serve_forever]
  J --> K[Accetta connessione]
  K --> L[Thread della connessione]
  K --> J
  L --> M[WSGIRequestHandler]
  M --> N[Applicazione WSGI Django]
```

Puoi semplificare il percorso quando studi il codice usando `--noreload`, che esegue `inner_run()` direttamente, e `--nothreading` per disabilitare i thread di connessione. Sono opzioni del server di sviluppo.

## 4. Che cos'è l'applicazione WSGI?

Il server HTTP deve sapere quale funzione invocare quando riceve una richiesta. Django usa WSGI (Web Server Gateway Interface), un protocollo Python tra il server HTTP e l'applicazione, con una callable che riceve `environ` e `start_response`.

Nel nostro progetto `WSGI_APPLICATION = 'config.wsgi.application'` in `settings.py`. Il comando runserver chiama `get_internal_wsgi_application()`, che importa l'oggetto da [`config/wsgi.py`](../config/wsgi.py).

```python
application = get_wsgi_application()
```

`django.core.wsgi.get_wsgi_application()` inizializza le app e restituisce un'istanza `django.core.handlers.wsgi.WSGIHandler`. Il suo metodo `__call__()` è il punto di ingresso Django per ogni richiesta dinamica. Con `DEBUG=1`, il comando staticfiles avvolge quell'istanza in `StaticFilesHandler` per gestire anche gli URL `/static/`.

Il server e l'applicazione hanno dunque due responsabilità distinte. `WSGIServer` riceve HTTP e mantiene aperta la porta. `WSGIHandler` trasforma la richiesta nel risultato prodotto dall'applicazione.

## 5. Una richiesta concretamente: aprire la classifica 2025

Immaginiamo che il browser già autenticato richieda `GET /classifica/?stagione=2025&regole=2026`.

```mermaid
sequenceDiagram
  participant B as Browser
  participant S as Thread WSGIRequestHandler
  participant W as WSGIHandler
  participant M as Middleware + resolver
  participant V as game.views.standings
  participant A as game.analytics.report
  participant DB as gruppo.sqlite3
  B->>S: GET /classifica/?stagione=2025&regole=2026
  S->>W: environ, start_response
  W->>M: WSGIRequest
  M->>V: callback risolto da config.urls
  V->>A: report(member, season, scoring_rules)
  A->>DB: query ORM (pronostici, risultati)
  DB-->>A: righe
  A-->>V: dizionario statistiche
  V-->>M: HttpResponse HTML
  M-->>W: risposta elaborata
  W-->>S: status, headers, body
  S-->>B: HTTP 200 + HTML
```

Più precisamente:

- `WSGIRequestHandler.handle()` legge la connessione, usando `handle_one_request()` per interpretare metodo, URL e intestazioni HTTP. Crea un `ServerHandler` e chiama `handler.run(self.server.get_app())`.
- `StaticFilesHandler.__call__()` inoltra la richiesta dinamica a `WSGIHandler.__call__()`. Quest'ultimo crea un `WSGIRequest` a partire da `environ` e chiama `BaseHandler.get_response()`.
- La catena dei middleware configurata in `config/settings.py` elabora la richiesta. `SessionMiddleware` legge il cookie di sessione e `AuthenticationMiddleware` rende disponibile `request.user`. Il middleware della lingua del progetto seleziona l'italiano o l'inglese. La protezione CSRF controlla le richieste che modificano lo stato, come il POST di un voto.
- `BaseHandler._get_response()` risolve l'URL usando `ROOT_URLCONF = 'config.urls'`. In [`config/urls.py`](../config/urls.py) la route `path('classifica/', views.standings, name='standings')` identifica la funzione da eseguire. La query string è accessibile tramite `request.GET`.
- In [`game/views.py`](../game/views.py), il decoratore `league_required` controlla autenticazione e iscrizione alla lega, seleziona la stagione e passa il membro e la stagione alla funzione `standings()`. Questa richiama `render_report()`.
- [`game/analytics.py`](../game/analytics.py) contiene `report()`, che interroga i modelli tramite Django ORM e costruisce le statistiche. Le query sono tradotte in SQL dal backend SQLite. Il selettore delle regole in questo esempio richiede il ricalcolo con il regolamento 2026 dei dati 2025.
- `render(request, 'game/standings.html', context)` usa il motore dei template e restituisce un `HttpResponse`. Il template eredita `game/base.html` e inserisce i valori della classifica nell'HTML.
- La risposta torna indietro attraverso i middleware. `WSGIHandler` passa lo status e le intestazioni a `start_response()`, e restituisce il body. Il `ServerHandler` di WSGI scrive la risposta sulla connessione TCP. Il browser interpreta il risultato e mostra la pagina.

Una richiesta separata per `GET /static/game/style.css` viene invece intercettata da StaticFilesHandler, che ricerca il file statico nelle app installate. Anche i JavaScript sono serviti con richieste HTTP separate. Il codice JavaScript viene eseguito nel browser.

## 6. E quando salvo un pronostico?

L'esempio completo, con il form prima e dopo il voto, è [all'inizio della guida](#post-salvare-un-pronostico). Qui ci sono i dettagli tecnici.

Il browser invia un `POST` a `/vota/<window_id>/` contenente le scelte. URL, middleware e gestore WSGI funzionano esattamente come per una richiesta GET. In questo caso `views.change_weekend()` invoca la funzione `vote()` in [`game/services.py`](../game/services.py). Il servizio controlla stato della stagione, iscrizione, finestra, identità e validità delle scelte. `transaction.atomic` raggruppa le scritture, compresi il pronostico e la revisione, in una transazione. La risposta normalmente reindirizza il browser al GP con un nuovo GET.

Nel nostro SQLite la modalità di transazione esplicita è `IMMEDIATE`. SQLite salva il database in un file locale e serializza gli scrittori. I thread del server possono elaborare richieste diverse, mentre Django gestisce connessioni al database legate al contesto di esecuzione. Il loop HTTP resta in ascolto tra una richiesta e l'altra. La sessione del giocatore è mantenuta tramite il cookie e la tabella delle sessioni Django nel database.

## 7. Come trovare esattamente il codice sul tuo PC

Dalla radice del progetto puoi verificare quale comando e quale implementazione Python stai usando senza avviare il server:

```bash
env -u PGDATABASE DEMO_SQLITE_PATH="$PWD/gruppo.sqlite3" DJANGO_DEBUG=1 poetry run python manage.py shell
```

Nella shell Python:

```python
import inspect
import django
import socketserver
from django.core.management import get_commands, load_command_class
from django.core.servers import basehttp
from django.core.handlers.wsgi import WSGIHandler
from django.core.handlers.base import BaseHandler

print(django.get_version())
app = get_commands()['runserver']
command = load_command_class(app, 'runserver')
print(type(command))
print(inspect.getsourcefile(type(command)))
print(inspect.getsource(basehttp.run))
print(inspect.getsource(socketserver.BaseServer.serve_forever))
print(inspect.getsource(basehttp.WSGIRequestHandler.handle_one_request))
print(inspect.getsource(WSGIHandler.__call__))
print(inspect.getsource(BaseHandler._get_response))
```

I sorgenti principali della versione installata si trovano sotto `.venv/lib/python3.13/site-packages/django/`:

| File | Cosa cercare |
|---|---|
| `core/management/__init__.py` | `execute_from_command_line`, `ManagementUtility.execute`, `get_commands` |
| `core/management/commands/runserver.py` | `Command.handle`, `run`, `inner_run` |
| `contrib/staticfiles/management/commands/runserver.py` | `Command.get_handler` |
| `utils/autoreload.py` | `run_with_reloader`, `start_django`, `restart_with_reloader` |
| `core/servers/basehttp.py` | `run`, `WSGIServer`, `WSGIRequestHandler` |
| `core/handlers/wsgi.py` | `WSGIHandler.__call__` |
| `core/handlers/base.py` | `BaseHandler.get_response`, `_get_response` |

`socketserver.py` appartiene alla libreria standard di Python. Ottieni il percorso preciso con `inspect.getsourcefile(socketserver.BaseServer)`.

## 8. Quando il sito viene esposto tramite tunnel

Il comando qui analizzato usa il server di sviluppo a scopo locale. Nel progetto esiste anche lo script `scripts/run_tunnel.py`, che può avviare Gunicorn e Cloudflare Tunnel. Gunicorn fornisce il proprio loop HTTP e richiama `config.wsgi_tunnel:application`, che avvolge un `WSGIHandler` in un gestore dedicato per i file statici. Cloudflare inoltra le connessioni HTTPS al server locale. In quel caso il percorso dalla callable WSGI al codice del progetto rimane quello descritto sopra. Il comando runserver con `DJANGO_DEBUG=1` è pensato per lo sviluppo sul PC.
