# F1 tra amici

Demo locale Django per pronosticare la pole e il podio, confrontare i punti e consultare le statistiche del gruppo. Monza e Monaco sono scenari di prova con orari relativi all’inizializzazione e una rosa dimostrativa.

## Quale database usare

Ogni partita è un file SQLite nella radice del progetto. Tutti i file `*.sqlite3` sono esclusi da Git e restano solo su questo PC. Il server usa il file indicato da `DEMO_SQLITE_PATH`; senza variabile usa `demo.sqlite3`. Lo script del tunnel usa invece `gruppo.sqlite3` (oppure `--db` / `F1_GRUPPO_DB`).

| File | A cosa serve | Account | Come si apre |
|---|---|---|---|
| `demo.sqlite3` | Prova da zero: Monza e Monaco con voti aperti | `ada` / `monza25` (gestore), `bruno` / `monaco15` | `env -u PGDATABASE DEMO_SQLITE_PATH="$PWD/demo.sqlite3" DJANGO_DEBUG=1 poetry run python manage.py runserver 127.0.0.1:8000` |
| `storico-2026.sqlite3` | Stagione 2026 del gruppo, sessioni chiuse e statistiche | `ada` / `monza25` (gestore, senza voti) e un account per amico; password in `.local/storico-2026-credenziali.json` | stesso comando con `DEMO_SQLITE_PATH="$PWD/storico-2026.sqlite3"` |
| `gruppo.sqlite3` | Partita vera con gli amici, persistente | account creati con `manage.py giocatori` | `poetry run python scripts/run_tunnel.py` |
| `demo-prova-locale.sqlite3`, `demo-backup-*.sqlite3` | Partite di prova precedenti, conservate | come la demo | come la demo, cambiando il percorso |

Si usa un database alla volta sulla porta 8000: ferma il server con `Ctrl+C` prima di aprirne un altro. Dopo un aggiornamento del codice esegui `poetry run python manage.py migrate` con la stessa `DEMO_SQLITE_PATH`; lo script del tunnel lo fa da solo.

**Rigenerare una demo da zero.** Sposta o cancella il file e ricrealo: `mv demo.sqlite3 demo-backup-$(date +%Y%m%d-%H%M).sqlite3`, poi con la stessa `DEMO_SQLITE_PATH` esegui `migrate` e `demo`. Il comando `demo` rifiuta un database già popolato.

**Preparare la stagione 2027.** Il comando `stagione_2027` importa 24 GP, 22 piloti e 11 squadre nel database selezionato. È ripetibile e conserva le rettifiche dei GP già presenti. Dopo le migrazioni, si può verificare l'importazione con `poetry run python manage.py stagione_2027 --dry-run` usando la stessa configurazione del database. Per caricare la stagione nella partita vera, selezionare esplicitamente `DEMO_SQLITE_PATH="$PWD/gruppo.sqlite3"` e usare il comando senza `--dry-run`, a server fermo e dopo un backup. Le aperture sono fissate provvisoriamente al giovedì alle 18:00 (Europe/Vienna), mentre le scadenze derivano dagli orari ufficiali delle sessioni. Prima di ogni weekend il gestore deve confermare l'orario del giro di formazione. I colori sono quelli del 2026 finché non saranno disponibili le livree 2027.

**Integrare lo storico 2026.** A server fermo, preparare una copia di collaudo del gruppo, applicare le migrazioni alla copia e usare `unisci_storico_2026` con `--inventario` per ottenere i nomi dei giocatori da associare. Preparare un file JSON locale e privato che associa ogni nome storico al suo nome di destinazione (anche il gestore). Una persona già iscritta mantiene l'account e la password attuali. I nuovi nomi ammessi con `--crea-account` diventano iscritti solo dello storico, senza accesso. Possono essere abilitati in seguito con `giocatori aggiungi`. Se il proprietario conferma l'uso delle password storiche già distribuite, `--abilita-storici` abilita subito i nuovi giocatori usando gli hash esistenti. I gestori storici richiedono un'abilitazione esplicita con una nuova password.

```bash
env -u PGDATABASE DEMO_SQLITE_PATH=/percorso/copia.sqlite3 poetry run python manage.py migrate
env -u PGDATABASE DEMO_SQLITE_PATH=/percorso/copia.sqlite3 poetry run python manage.py unisci_storico_2026 storico-2026.sqlite3 --inventario
env -u PGDATABASE DEMO_SQLITE_PATH=/percorso/copia.sqlite3 poetry run python manage.py unisci_storico_2026 storico-2026.sqlite3 --mappa /percorso/mappa.json --crea-account --dry-run
```

La simulazione ricalcola tutti i punteggi e annulla la transazione. Dopo la verifica, ripetere senza `--dry-run` sulla copia di collaudo. Il comando rifiuta una stagione 2026 già presente, per evitare duplicazioni. L'originale e la partita vera richiedono una decisione esplicita prima della sostituzione. Nel sito il selettore «Stagione» consente di consultare i GP, la classifica e le statistiche del 2026 archiviato. Per modificare il proprio nome utente o la password, aprire l'account dall'avatar nella barra superiore.

**Cosa succede quando chiudi l'hosting.** Fermare il server (`Ctrl+C`), lo script del tunnel o spegnere il PC non cancella nulla: voti, risultati e account restano nel file `.sqlite3` e ritornano al successivo avvio sullo stesso file. Con il tunnel spento gli amici non raggiungono l'app; al riavvio lo script stampa un indirizzo nuovo da rimandare. I dati spariscono solo se cancelli o sovrascrivi il file: per la partita vera fai una copia di `gruppo.sqlite3` a server fermo, per esempio `cp gruppo.sqlite3 ~/backup/gruppo-$(date +%F).sqlite3`.

## Avvio in Linux o WSL

Da una copia nuova, con Poetry e Python 3.11–3.13 (qui 3.13 da pyenv: `poetry env use ~/.pyenv/versions/3.13.14/bin/python`), esegui nella radice del progetto

```bash
unset PGDATABASE DEMO_SQLITE_PATH
poetry install
poetry run python manage.py migrate
poetry run python manage.py demo
DJANGO_DEBUG=1 poetry run python manage.py runserver 127.0.0.1:8000
```

Apri [la demo](http://127.0.0.1:8000/). Se il database è già inizializzato basta l’ultimo comando. Le credenziali dimostrative sono pubbliche. Mantieni il server su localhost. La modalità debug consente al server di sviluppo di servire anche i fogli di stile.

| Utente | Password demo | Accesso |
|---|---|---|
| ada | monza25 | Giocatrice e gestione GP |
| bruno | monaco15 | Giocatore |

Per riaprire in WSL la partita preparata per il collaudo del 20 dicembre, usa il suo database dalla radice del progetto. Le scadenze e i voti salvati si conservano al riavvio.

```bash
env -u PGDATABASE DEMO_SQLITE_PATH="$PWD/demo-prova-locale.sqlite3" DJANGO_DEBUG=1 \
  "$HOME/.local/bin/poetry" run python manage.py runserver 127.0.0.1:8000
```

Per ricominciare con nuove scadenze senza perdere le partite già giocate, esegui `export DEMO_SQLITE_PATH="$PWD/demo-$(date +%s).sqlite3"` con `PGDATABASE` disattivata e ripeti gli ultimi tre comandi. Il comando `demo` rifiuta di reinizializzare un database con utenti, gruppi o stagioni. Se impostata, `PGDATABASE` seleziona invece PostgreSQL. Riserva alla demo un database vuoto e dedicato.

## Prova un weekend

1. Apri due finestre con sessioni separate, ad esempio una normale e una privata. Accedi con i due account.
2. A Monza scegli la pole di Norris per Ada e di Leclerc per Bruno. Per entrambi scegli Norris, Leclerc e Verstappen sul podio. Salva pole e podio separatamente.
3. Con Ada apri **Gestione GP**, conferma e chiudi la pole. Ricaricando la pagina di Bruno, vedrai entrambe le pole e il podio resterà segreto. La chiusura manuale è definitiva nella demo.
4. Chiudi il podio e pubblica i risultati uguali alle scelte di Ada. Controlla **Classifica** e **Statistiche**. Ada ottiene 25 e Bruno 15. Rettifica la pole in favore di Leclerc e verifica che i due totali si scambino.
5. A Monaco salva entrambe le scelte con un solo invio. La chiusura svela pole e podio insieme.

## Verifiche

```bash
poetry run python manage.py check
poetry run python manage.py makemigrations --check --dry-run
poetry run python manage.py test
```

Il test facoltativo con Chromium usa un database di test e un server locale temporaneo.

```bash
poetry install --with browser
poetry run playwright install chromium --only-shell
poetry run python manage.py test game.browser
```

[Team e schede degli agenti](AGENTS.md) · [Stato del progetto](docs/status_report.md) · [Regolamento](docs/game_rules.md) · [Schema](docs/database_design.md) · [Statistiche](docs/analytics.md)

## Accesso degli amici via tunnel

La partita vera del gruppo usa un database separato dalla demo (`gruppo.sqlite3` nella radice, escluso da Git) e si apre agli amici con un tunnel rapido Cloudflare verso questo PC. L'indirizzo `https://….trycloudflare.com` cambia a ogni avvio e funziona solo finché il comando resta attivo.

Iscrivi i giocatori. La password compare una sola volta: mandala all'amico in privato.

```bash
unset PGDATABASE DEMO_SQLITE_PATH
poetry install
poetry run python manage.py migrate --settings=config.settings_tunnel
poetry run python manage.py giocatori --settings=config.settings_tunnel aggiungi NOME --gestore
poetry run python manage.py giocatori --settings=config.settings_tunnel aggiungi AMICO
poetry run python manage.py giocatori --settings=config.settings_tunnel elenco
```

`reimposta NOME` genera una nuova password e chiude le sessioni aperte; `disattiva NOME` toglie l'accesso mantenendo voti e punti. Il primo `aggiungi` crea il gruppo e la stagione se mancano (`--stagione 2027` per sceglierla).

Apri la partita con `poetry run python scripts/run_tunnel.py`. Il comando applica le migrazioni, avvia il server su 127.0.0.1 e il tunnel e stampa l'indirizzo da mandare agli amici. `Ctrl+C` ferma tutto. Usa `.local/cloudflared-phone` se presente, altrimenti `cloudflared` nel PATH (`--cloudflared PERCORSO` per sceglierlo). `--db PERCORSO` o `F1_GRUPPO_DB` cambiano database; i database demo sono rifiutati.

Limiti: chi conosce l'indirizzo vede la pagina di accesso e la protezione è la password; Cloudflare termina HTTPS e vede il traffico; non c'è limite ai tentativi di accesso. Senza un calendario caricato la pagina dei GP mostra «Nessun GP in calendario». Spegni il tunnel quando non serve.
