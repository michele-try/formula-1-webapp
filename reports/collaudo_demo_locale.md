# Collaudo della demo locale · 20 dicembre 2026

Il Project Lead ha ripreso l'incarico dalla conversazione CLI del progetto. L'obiettivo era consegnare una partita giocabile con due account, un GP ordinario e Monaco.

## Prove del Lead

| Percorso | Risultato osservato |
|---|---|
| Avvio da WSL | Migrazioni applicate a un nuovo SQLite e comando `demo` completato. Login HTTP 200 da Ubuntu e Windows. |
| Controlli applicativi | `manage.py check` superato. `makemigrations --check --dry-run` non ha rilevato modifiche. I 19 test Django sono passati su database di test. |
| Gioco in Chromium | Due sessioni browser a 1340 e 375 px. A Monza ciascun giocatore ha inviato due schede, a Monaco una sola. Dopo la chiusura e la pubblicazione, classifica a 50 e 30 punti, sei sezioni statistiche e sei invii. Logout riuscito per entrambi. |
| Layout | Una prima misura della classifica precedeva il caricamento del CSS. Dopo la sincronizzazione con `load`, due esecuzioni complete di `game.browser` sono passate. |

## Consegna al proprietario

La partita del proprietario usa `demo-prova-locale.sqlite3`. Gli invii di collaudo sono avvenuti su database temporanei. Gli orari sono relativi alla creazione della partita e i risultati si pubblicano da **Gestione GP**. Gli account, il riavvio e la procedura per creare una nuova partita sono nel [README](../README.md).

La regola sulle sostituzioni rimane aperta. Ogni scelta punta all'iscrizione di un pilota a una sessione. Prima di introdurre sostituzioni occorre decidere se il pronostico resta sul pilota originario o segue la vettura. Le due gare dimostrative usano una rosa fissa.
