# Ripresa del Lead in Claude Code · 20 dicembre 2026

## Contesto

Il proprietario ha chiesto di riprendere la conversazione condivisa su ChatGPT come Lead. Il link non è leggibile da un client automatico: la pagina restituisce solo l'intestazione e carica la conversazione via JavaScript o dopo il login. La ripresa si basa quindi su `status.md`, `docs/status_report.md`, backlog e report già presenti.

## Lavoro svolto

- Il Lead ha creato la skill generica `instantiate-generic-team` accanto alla skill `instantiate-research-team` di Claude, nella cartella `.claude/skills/` del repository di lavoro. È scritta in inglese e include il modello, i template e lo script di verifica `run_check_team.py`.
- Il Lead ha applicato la skill al progetto: sei file in `.claude/agents/` (`database-architect`, `backend`, `data-science`, `frontend-ux`, `qa-f1`, `ai-adoption-lead`) rimandano alle schede `.agents/*.md`, che restano la fonte unica dei ruoli. `TEAM.md` li elenca. Il controllo `run_check_team.py .` è passato con 0 errori e 0 avvisi.
- In questa sessione non sono stati avviati specialisti. Esiste solo un agente di supporto, usato per tentare la lettura del link.

## Verifiche del Lead

| Prova | Esito |
|---|---|
| `poetry run python manage.py check` | nessun problema |
| `poetry run python manage.py test` | 19 test superati, database di test creato e distrutto |
| `curl http://127.0.0.1:8000/` | 302 verso il login: il server demo è attivo |
| Copertura della scadenza | `test_opening_inclusive_deadline_exclusive_and_history` copre l'apertura inclusa e la chiusura esclusa |

Non è stato eseguito un collaudo manuale né il test Chromium in questa sessione.

## Punti aperti per il proprietario

1. Riscontro sulla partita demo, cioè Monza e Monaco su `demo-prova-locale.sqlite3`.
2. Sostituzione del pilota. La proposta in `docs/database_design.md` è che il voto resti sul pilota scelto e che l'autore riceva un avviso se la lista cambia prima del blocco, senza trasferimenti automatici.
3. Q3 assente o sessione annullata, parità in classifica: le proposte sono nella stessa sezione.
4. L'accesso web per gli amici deve essere pronto per il primo GP 2027?

## Prossimo passo

Dopo le decisioni 2 e 3, incaricare `database-architect` e `backend` dell'implementazione e `qa-f1` degli scenari A2 in parallelo, con file distinti.
