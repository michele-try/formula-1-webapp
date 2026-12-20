# Consegna QA al Project Lead

Il QA ha rieseguito il percorso dei due giocatori dal modulo `game.browser` in Ubuntu WSL il 20 dicembre 2026. Il runner Django ha creato il database di test, inizializzato la demo con due giocatori e due GP e distrutto il database al termine.

```bash
env -u PGDATABASE DEMO_SQLITE_PATH=demo-prova-locale.sqlite3 poetry run python manage.py test game.browser
```

**Esito osservato:** un test superato in 6,292 secondi, zero problemi nel controllo di sistema. Nessuna anomalia osservata in questa esecuzione. Il QA ha rieseguito lo scenario Chromium esistente. La verifica puntuale dell’istante di scadenza, una seconda implementazione delle asserzioni e il collaudo su dispositivo fisico restano fuori da questa consegna.
