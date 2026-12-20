# Riscontro grafico del proprietario · 20 dicembre 2026

## Consegne

| Agente | Lavoro | Verifiche dichiarate |
|---|---|---|
| `database-architect` | `Driver.short_name`, `Team.color`, `SessionEntry.color`, migrazione 0004 con dati, demo aggiornata, 7 test | 81 test OK; migrazione avanti e indietro su copia usa e getta |
| `data-science` | Classifica con Bonus e senza "(tu)", dettaglio weekend della stagione in corso in ordine decrescente con tendine, Migliori amici una riga per giocatore, pagina privata `/miei-piloti/` | 88 test OK; screenshot guardati |
| `frontend-ux` | Tabella unica Giocatore · Pole · P1–P3 · Punti con riga Risultato in cima, lucchetto sul podio segreto, cognomi, menù accessibile con quadratino colore e sigla (`driver-select.js`), fallback senza JS | 88 test e test Chromium OK; 13 screenshot guardati |

## Verifica del Lead

`check` senza problemi, `makemigrations --check` senza modifiche, `manage.py test` con 88 test OK. Il Lead ha guardato tre screenshot: tabella della lega a 375 px con pole chiusa e podio segreto, menù aperto a 375 px e classifica a 1200 px. Sono coerenti con le richieste. Difetto minore: l'intestazione "Giocatore" della classifica non è allineata alla colonna dei nomi. Documentazione aggiornata dal Lead in `docs/analytics.md`.

## Aperto

- Revisione indipendente della segretezza in corso (`qa-f1`, nuovo file `game/test_scenarios_ui.py`).
- I database locali sono ancora alla migrazione 0003 e vanno migrati prima dell'uso. Risultano due processi `runserver` avviati alle 18:15 e alle 18:40 sul database predefinito `demo.sqlite3`; è in ascolto quello delle 18:40. `gruppo.sqlite3` contiene 3 utenti (modificato alle 17:47).
- Correzione manuale di cognomi e colori da prevedere in Gestione GP.

## Revisione indipendente QA (agente `qa-f1`)

- Nuovo file `game/test_scenarios_ui.py`: 19 test con esiti calcolati a mano. La prova sulla segretezza confronta l'HTML prima e dopo la modifica di un voto ancora segreto.
- Nessuna fuga di voti segreti, nessun difetto raggiungibile dall'app. Verifica del Lead: suite completa con 107 test, `OK (expected failures=1)`.
- Difetto latente: con un limite anticipato dopo gli invii, `recalculate` conta revisioni tardive che `report` scarta. Oggi si ottiene solo modificando il database. Affidato a `backend` per allineare le due regole.
- Da decidere: un giocatore senza scelte valutate non compare in Migliori amici; "(tu)" resta nelle legende della dashboard.

## Regola unica sui voti validi (agenti `backend` e `qa-f1`)

- `services.counted_revisions()`: per ogni pronostico conta l'ultima versione con apertura <= invio < limite effettivo. Usata da `recalculate`, dalla pagina del weekend e da `report`. Nuovo test `EarlierDeadlineTests`.
- La QA ha riformulato `LateRevisionConsistencyTests` ("Assente" vale 0 nel confronto dei punti) e aggiunto il caso della versione precedente valida (25/0/5 coerente in tabella, classifica e «I miei piloti»).
- Verifica del Lead: `check` e `makemigrations --check` puliti, suite completa con 109 test OK, senza fallimenti attesi.
- Limite: lo spostamento del limite dopo la chiusura non ha ancora una procedura nell'app (C3); le prove lo simulano nel database.
