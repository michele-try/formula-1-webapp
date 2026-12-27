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

**Griglie di partenza.** Ada le scarica da Gestione GP dopo la qualifica e di nuovo a gara finita: con le regole 2027 determinano i guadagni. Per lo storico: `poetry run python manage.py griglia --anno 2025 2026` (`--dry-run` per provare senza salvare).

**Stagione `compile_test` del gruppo.** Dal selettore Stagione scegli `compile_test` e premi Vai. I cinque GP fittizi usano la griglia 2027 e hanno pole e podio aperti senza scadenza automatica. Ada decide quando chiudere ciascuna votazione in Gestione GP, quindi pubblica o rettifica i risultati. Classifica e statistiche sono dedicate alla stagione di prova. Per accedere via Cloudflare, avvia `poetry run python scripts/run_tunnel.py` e condividi il link stampato con gli amici. I giocatori usano le proprie credenziali. Il comando `poetry run python manage.py compile_test --settings=config.settings_tunnel` crea la stagione se manca, e conserva le votazioni già fatte se è già presente. Le anagrafiche di piloti e squadre sono condivise con il 2027. In Gestione GP, Ada può azzerare la stagione di prova con conferma esplicita: elimina pronostici, risultati e punteggi, poi riapre tutti i GP, mantenendo calendario, sessioni e anagrafiche.

**Integrare lo storico 2026.** A server fermo, preparare una copia di collaudo del gruppo, applicare le migrazioni alla copia e usare `unisci_storico_2026` con `--inventario` per ottenere i nomi dei giocatori da associare. Preparare un file JSON locale e privato che associa ogni nome storico al suo nome di destinazione (anche il gestore). Una persona già iscritta mantiene l'account e la password attuali. I nuovi nomi ammessi con `--crea-account` diventano iscritti solo dello storico, senza accesso. Possono essere abilitati in seguito con `giocatori aggiungi`. Se il proprietario conferma l'uso delle password storiche già distribuite, `--abilita-storici` abilita subito i nuovi giocatori usando gli hash esistenti. I gestori storici richiedono un'abilitazione esplicita con una nuova password.

```bash
env -u PGDATABASE DEMO_SQLITE_PATH=/percorso/copia.sqlite3 poetry run python manage.py migrate
env -u PGDATABASE DEMO_SQLITE_PATH=/percorso/copia.sqlite3 poetry run python manage.py unisci_storico_2026 storico-2026.sqlite3 --inventario
env -u PGDATABASE DEMO_SQLITE_PATH=/percorso/copia.sqlite3 poetry run python manage.py unisci_storico_2026 storico-2026.sqlite3 --mappa /percorso/mappa.json --crea-account --dry-run
```

La simulazione ricalcola tutti i punteggi e annulla la transazione. Dopo la verifica, ripetere senza `--dry-run` sulla copia di collaudo. Il comando rifiuta una stagione 2026 già presente, per evitare duplicazioni. L'originale e la partita vera richiedono una decisione esplicita prima della sostituzione. Nel sito il selettore «Stagione» consente di consultare i GP, la classifica e le statistiche del 2026 archiviato. Dall'avatar nella barra superiore si apre l'account per cambiare la password. Il nome utente è fisso. La bandiera consente di scegliere italiano (predefinito) o inglese.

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

## Server del gruppo

La partita vera gira su un server Hetzner con Ubuntu 26.04, all'indirizzo `https://formula1wfriends.com/`. Il database è `/srv/f1/data/gruppo.sqlite3` sul server; `gruppo.sqlite3` su questo PC è una copia, ferma all'ultimo download. **Non avviare `scripts/run_tunnel.py` su questo PC senza `--rapido`:** userebbe lo stesso tunnel e dividerebbe i giocatori fra due database.

Si entra con `ssh f1-hetzner` (solo con chiave). Il servizio `f1` avvia sito e tunnel con l'utente `f1`, riparte da solo dopo un errore o un riavvio e applica le migrazioni.

| Comando sul server | Cosa fa |
|---|---|
| `f1-update` | Backup, ultimo codice di `main`, dipendenze, controllo e riavvio. Se il sito non risponde torna al codice di prima |
| `f1-manage giocatori aggiungi AMICO` | Crea l'account e stampa la password una sola volta |
| `f1-manage giocatori elenco` | Qualsiasi comando di `manage.py` sul database del gruppo |
| `f1-backup` | Backup immediato in `/srv/f1/backup`; ne parte uno ogni giorno alle 03:30 UTC e restano gli ultimi 30 |
| `f1-status` | Riepilogo: sito, versione, ultimo aggiornamento, ultimo backup, memoria e disco |
| `journalctl -u f1 -n 50` | Ultimi messaggi del sito |
| `journalctl -u f1-autoupdate -n 50` | Ultimi aggiornamenti automatici |

Il codice sta in `/srv/f1/app`, un clone di questo repository. Non modificarlo lì: cambia solo con gli aggiornamenti.

### Pubblicare una modifica

1. `git switch main && git pull`, poi `git switch -c nome-branch`.
2. Modifica, prova in locale, commit e `git push -u origin nome-branch`.
3. Apri la pull request verso `main` su GitHub. [Test](.github/workflows/test.yml) esegue controllo, migrazioni e test.
4. Con i test verdi fai il merge. Entro circa due minuti il server scarica `main` e si riavvia; il sito resta fermo per qualche secondo, quindi evita gli ultimi minuti prima di una chiusura dei voti.

Se la nuova versione non risponde, il server torna al codice precedente e non la ritenta: serve un'altra modifica su `main`, oppure `f1-update` a mano. Le migrazioni già applicate non vengono annullate; prima di ogni aggiornamento c'è un backup.

### Provare in locale con i dati veri

```bash
poetry run python utils/download_database.py
export DEMO_SQLITE_PATH="$PWD/gruppo.sqlite3" DJANGO_DEBUG=1
poetry run python manage.py migrate
poetry run python manage.py runserver
```

Lo script sostituisce `gruppo.sqlite3` con una copia controllata e conserva la precedente in `.local/database/`. Le modifiche locali non tornano mai sul server.

Per tornare a un backup, sul server (`FILE` è il nome del backup scelto):

```bash
f1-backup
systemctl stop f1
gunzip -c /srv/f1/backup/FILE > /srv/f1/data/gruppo.sqlite3
systemctl start f1
```

## Script in `utils/`

| Script | Cosa fa |
|---|---|
| `download_database.py` | Scarica dal server una copia del database |
| `run_read_database.py` | Mostra tabelle e utenti; recupera o reimposta una password |
| `download_results.py` | Salva le classifiche di tutte le sessioni 2025 e 2026 in `utils/f1_results_for_analysis.sqlite`, fuori da Git. Rilanciato, scarica solo le sessioni mancanti |
| `rule_exploration.py` | Grafici su guadagni in griglia, punti attesi e FP3 di chi fa la pole |

## Hosting online temporaneo per gli amici (Cloudflare)

Questa sezione riguarda le prove da questo PC. Il server locale usa `gruppo.sqlite3`. Il tunnel rapido Cloudflare crea un indirizzo HTTPS pubblico temporaneo (`https://….trycloudflare.com`) che puoi inviare agli amici. Per entrare ciascuno deve avere un account attivo, con nome utente e password personali. L'indirizzo cambia a ogni avvio e funziona mentre il PC è acceso, connesso a Internet e lo script è attivo.

### 1. Preparare il gruppo

Apri un terminale nella radice di questo repository. Se il gruppo è già pronto, puoi saltare la creazione degli account. Prima di un aggiornamento, a server fermo, salva una copia privata del database.

```bash
unset PGDATABASE DEMO_SQLITE_PATH F1_GRUPPO_DB
poetry install
poetry run python manage.py migrate --settings=config.settings_tunnel
poetry run python manage.py giocatori --settings=config.settings_tunnel elenco
```

Per aggiungere un nuovo amico o abilitare un iscritto dello storico, sostituisci `AMICO` con il suo nome utente. Per creare un nuovo account gestore usa anche `--gestore`.

```bash
poetry run python manage.py giocatori --settings=config.settings_tunnel aggiungi AMICO
```

Per creare soltanto l'account e lasciare che sia il gestore della lega ad accettare la richiesta dal sito, aggiungi `--in-attesa`. Il gestore della lega (chi accetta e rimuove gli iscritti, da Il mio account) è il primo iscritto; per cambiarlo:

```bash
poetry run python manage.py giocatori --settings=config.settings_tunnel proprietario AMICO
```

La password iniziale generata viene mostrata una sola volta. Comunicala in privato al giocatore insieme al suo nome utente. L'iscritto può sostituirla dalla pagina Account (avatar in alto). Il nome utente è fisso per questo MVP e il giocatore conserva l'identità interna con tutti i voti e i punti.

### 2. Avviare il server e condividere il link

**Indirizzo fisso.** Con un dominio gestito da Cloudflare, collegalo una volta sola. Il comando mostra un link per autorizzarlo dal browser:

```bash
poetry run python scripts/run_tunnel.py --configura-dominio formula1wfriends.com
```

Da allora il comando di avvio qui sotto usa sempre `https://formula1wfriends.com/`; con `--rapido` torna a un indirizzo temporaneo. Le credenziali restano in `.local/`: chi le possiede può rispondere al posto del sito, quindi non vanno condivise. Tieni acceso un solo computer alla volta, altrimenti i giocatori verrebbero distribuiti fra due database diversi. Il resto di questa sezione descrive soprattutto l'indirizzo temporaneo.

```bash
poetry run python scripts/run_tunnel.py
```

Lo script applica le migrazioni, avvia Gunicorn su `127.0.0.1`, apre il tunnel e stampa il link da inviare agli amici. Usa `.local/cloudflared-phone` se presente, altrimenti `cloudflared` nel PATH (scaricabile dalle [istruzioni Cloudflare](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)). Puoi indicare un eseguibile esplicitamente con `--cloudflared PERCORSO`.

Lo script attende la connessione Cloudflare e verifica la pagina di accesso pubblica via HTTPS. Se il DNS locale non risponde, prova anche con resolver pubblici, mantenendo la verifica del certificato TLS sul nome del sito. Se il link non diventa raggiungibile entro 90 secondi, lo script chiude il tunnel, attende un secondo e ne apre uno nuovo. Dopo tre tentativi falliti si ferma, per non far scattare il blocco di Cloudflare. Il tempo di prova si cambia con `--prova-link SECONDI`; sotto i 60 si rischia di scartare link validi, perché i resolver ricordano per un minuto un nome non ancora pubblicato. Dopo il primo tentativo anche gli errori di connessione vengono riprovati e contano fra i tre. Da quando compare «Link di invito» l'indirizzo non viene più sostituito, anche se la rete si interrompe per un po'. Condividi solo quel link, non quello «da verificare». Il messaggio distingue anche il caso in cui il sito funziona tramite un resolver pubblico ma il PC ha ancora problemi di DNS. La verifica del resolver pubblico riguarda lo script e non modifica il DNS del PC.

Apri il link da un secondo dispositivo, preferibilmente un telefono sulla rete mobile, e verifica che compaia la pagina di accesso. Se compare HTTP 429 durante l’avvio del tunnel, Cloudflare sta limitando le richieste di creazione: lo script si ferma e mostra l'ora dopo cui riprovare. Dopo il login controlla calendario, classifica, cambio lingua e pagina Account. Gli indirizzi diretti delle pagine richiedono un account iscritto. Condividi il link e le credenziali iniziali individuali privatamente.

Lascia il terminale aperto durante la prova. Per fermare tutto premi `Ctrl+C` nel terminale. Al riavvio comunica il nuovo link. Il database persiste anche dopo lo spegnimento del PC.

Per collaudare un database alternativo, usa `--db /percorso/collaudo.sqlite3` con account sintetici e attivi. Per i comandi `manage.py` corrispondenti imposta `F1_GRUPPO_DB` allo stesso percorso. Lo script rifiuta i database demo, che contengono credenziali note.

### 3. Recupero dell'accesso e amministrazione

Da un secondo terminale, nel repository e con lo stesso database del server, puoi consultare l'elenco, generare una nuova password per un amico che ha dimenticato la sua o togliere un iscritto dalla lega.

```bash
poetry run python manage.py giocatori --settings=config.settings_tunnel elenco
poetry run python manage.py giocatori --settings=config.settings_tunnel reimposta AMICO
poetry run python manage.py giocatori --settings=config.settings_tunnel disattiva AMICO
```

La password precedente è conservata soltanto sotto forma di hash, quindi non è leggibile dal database. `reimposta` stampa una nuova password e invalida le sessioni precedenti del giocatore. I voti e i punti rimangono associati alla sua identità. `disattiva` toglie il giocatore dalla lega preservando lo storico: può ancora accedere, ma solo per chiedere di rientrare.

In alternativa, `utils/run_read_database.py` riceve direttamente il file del database:

```bash
poetry run python utils/run_read_database.py list_users gruppo.sqlite3
poetry run python utils/run_read_database.py recover_user_password gruppo.sqlite3
poetry run python utils/run_read_database.py recover_user_password gruppo.sqlite3 AMICO --reset
poetry run python utils/run_read_database.py read_database gruppo.sqlite3 --tabella game_season
```

`recover_user_password` stampa nome utente e password per chi usa ancora quella salvata in `.local/storico-2026-credenziali.json` (o nel file indicato con `--credenziali`). Per gli altri indica «non recuperabile»: con `--reset` si genera e si stampa una nuova password. Solo `--reset` modifica il database. `read_database` richiede pandas, incluso nel gruppo Poetry `analisi`, e mostra anche dati riservati come gli hash.

### 4. Limiti della prova e hosting successivo

Chi conosce l'URL può raggiungere il login. Il tunnel limita gli invii al login a 12 per indirizzo IP in 60 secondi. Cloudflare termina la connessione HTTPS e inoltra il traffico a questo PC. Se il calendario è vuoto, prepara la stagione come descritto sopra. Spegni il tunnel quando non serve.

Dopo l'MVP, un Cloudflare Tunnel con un nome stabile consentirà di mantenere lo stesso indirizzo. Per configurarlo servono un account Cloudflare e un dominio gestito da Cloudflare. Per avere il gioco sempre disponibile occorre inoltre far girare Django e il database su una macchina sempre raggiungibile. I Quick Tunnel sono destinati a prove temporanee e Cloudflare non garantisce la loro disponibilità ([documentazione Cloudflare](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)).
