# Sostituzioni e sessioni annullate · 20 dicembre 2026

## Backend (agente `backend`, consegna ricevuta)

- Modello: `Session.cancelled`; `SessionEntry.status` (active/replaced/withdrawn) e `SessionEntry.replaces`; numero univoco solo tra iscrizioni attive. Migrazione `0003_session_cancel_and_substitution`, con default compatibili.
- Servizi: `cancel_session`, `replace_entry`; voti e risultati respingono iscrizioni non attive; `publish` respinge le sessioni annullate; `recalculate` le esclude.
- Interfaccia: avviso all'autore, "(non partecipa)", moduli Annulla/Ripristina/Partecipanti in Gestione GP, via POST `operazione` sul percorso `risultato/<id>/`.
- Scelta tecnica del backend accettata dal Lead: l'annullamento ritira il risultato ufficiale (resta nello storico); il ripristino richiede di ripubblicarlo.
- Dichiarato dall'agente: 25 test OK, migrazione provata avanti e indietro su database usa e getta, test Chromium OK.

## Verifica del Lead

`check` senza problemi, `makemigrations --check` senza modifiche, `manage.py test`: 25 test OK. Revisione indipendente affidata a `qa-f1`.

## Limiti

Concorrenza non provata su PostgreSQL. Layout dei nuovi moduli affidato a `frontend-ux`. La migrazione 0003 non è ancora applicata a `demo-prova-locale.sqlite3`.

## In corso

`data-science` (sessioni annullate nelle statistiche; voto su pilota non partecipante contato come errore in via provvisoria), `qa-f1` (scenari A2 indipendenti), `frontend-ux` (moduli e avvisi su telefono e desktop), in parallelo su file distinti.

## Data Science (agente `data-science`, consegna ricevuta)

- `game/analytics.py`: sessioni annullate etichettate "Annullata", escluse da occasioni, precisione, partecipazione, scelte e `pending`; nuovo `cancelled_count`. Regola provvisoria isolata in `INACTIVE_PICK_IS_MISS = True` (voto su pilota non partecipante = errore).
- `dashboard.html`: nota con il numero di sessioni annullate. Cinque test nuovi, tra cui la parità 1, 1, 3 con tre giocatori.
- Verifica del Lead: `test game.test_analytics game.tests` con 29 test OK. Resa visiva della dashboard non verificata.
- Questioni aperte: conferma del proprietario su `INACTIVE_PICK_IS_MISS`; i voti delle sessioni annullate restano nella vista "Anticipo del voto" (coerente con docs/analytics.md, che le esclude solo da precisione, partecipazione e scelte); `standings.html` non mostra le annullate.

## QA F1 (agente `qa-f1`, revisione indipendente, consegna ricevuta)

- Nuovo file `game/test_scenarios_a2.py`: 23 test in 6 classi, esiti derivati dal regolamento senza leggere `game/tests.py`. Nessun bug trovato.
- Dichiarato dall'agente: 23/23 OK; suite completa 52 test OK (con weekend.html in modifica da parte del Frontend).
- Non coperto: PostgreSQL e concorrenza, limiti al secondo con orologio simulato, resa grafica dell'avviso.
- Questioni di regola: annullamento prima della scadenza (oggi vietato; a Monaco la chiusura blocca anche la pole); annullare una sostituzione inserita per errore (oggi impossibile); voto da aggiornare reinviando l'intero podio (coerente, scelta UI del Lead); sostituzione bloccata per piloti nel risultato ufficiale (coerente: una squalifica passa dalla rettifica del risultato).

## Frontend e UX (agente `frontend-ux`, consegna ricevuta)

- `weekend.html` e `style.css`: avviso di sostituzione `swap-alert` con `role="alert"` (non collide con `.notice`), scelte "(non partecipa)" e sessioni annullate evidenziate, Gestione GP divisa in "Votazioni e risultati" e "Piloti che non partecipano", testi corretti ("Podio · gara annullata", "Annulla la qualifica/gara"). Nomi dei campi, URL e logica invariati.
- Dichiarato dall'agente: larghezze senza scroll orizzontale a 375 e 1340 px in 8 casi, test Chromium OK, navigazione da tastiera provata.
- Verifica del Lead: `test game.tests game.test_analytics game.test_scenarios_a2` con 52 test OK dopo tutte e tre le consegne; screenshot ada 375 px su Monza guardato dal Lead: avviso, sessione annullata e moduli leggibili.
- Proposte aperte: errore esplicito se il gestore indica sia un pilota in elenco sia un nuovo pilota; badge "Annullata" al posto di "Chiuso" nella scheda della sessione annullata.

## Accesso via tunnel rapido (agente `backend`, seconda consegna)

- Creati `config/settings_tunnel.py`, `config/wsgi_tunnel.py`, `scripts/run_tunnel.py`, `game/management/commands/giocatori.py`, `game/test_tunnel.py` (22 test). Aggiunto `gunicorn` con Poetry.
- Dichiarato dall'agente: prova di fumo locale con uno stub al posto di cloudflared (login, statici, host estraneo 400, redirect HTTPS, risalite 404, CSRF, logout, arresto pulito, rifiuto dei database demo). cloudflared vero mai avviato.
- Verifica del Lead: suite completa con 74 test OK; `check --deploy` con le impostazioni del tunnel lascia solo W021 (HSTS preload, volutamente spento per un sottodominio non nostro); `--help` dello script corretto. Sezione README aggiunta dal Lead.
- Limiti: senza calendario `/` risponde 404; nessun limite ai tentativi di login; tunnel reale e telefono non provati.
- Anomalie da chiarire: `openpyxl` aggiunto a `pyproject.toml` e `poetry.lock` alle 17:27 e `gruppo.sqlite3` vuoto ma migrato creato alle 17:30 da un attore diverso dagli agenti incaricati. Ipotesi, non verificata: una sessione Codex o un'esecuzione di `.local/import_history.py`. Lasciati intatti.
