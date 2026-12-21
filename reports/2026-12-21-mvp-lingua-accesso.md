# Consegna · Lingue e accesso MVP

## Incarichi

- Frontend e UX, agente `lingue` (`gpt-6.3-astra`, high). Interfaccia, selettore, cataloghi e messaggi dinamici. Output in template game, static, impostazioni i18n, viste e servizi, catalogo inglese.
- Backend, agente `accesso` (`gpt-6.3-astra`, high). Account con identità fissa, autenticazione, limite tentativi e avvio tunnel. Output in vista e template account, impostazioni/script tunnel e test.
- QA, agente `qa` (`gpt-6.2-sol`, medium). Prove indipendenti su lingua, credenziali, identità, browser e lancio Gunicorn con tunnel simulato. Output in `game/test_mvp_access_i18n.py` e `game/browser_season.py`.
- Project Lead. Integrazione, README, verifiche finali, prova HTTPS Cloudflare, stato e handover.

## Esito e decisioni

Italiano predefinito anche su browser configurato in inglese. La preferenza è esplicita e persistente sullo stesso browser e sito. Bandiere accessibili da tastiera, anche prima dell'accesso. Nomi propri dei partecipanti e dati di gioco conservati. Username fisso per il primo test. La password viene verificata e memorizzata mediante hash Django; il recupero amministrativo genera una nuova password. URL del tunnel condiviso con amici pre-iscritti, credenziali individuali comunicate privatamente. Il limitatore agli invii di login opera soltanto nella configurazione tunnel. Nessuna migrazione dati necessaria.

## Evidenze e limiti

- QA indipendente: 4 nuovi test di lingua e accesso, 35 test account/tunnel, Chromium 375/1340 px, launcher simulato con Gunicorn reale su loopback, risposte login e CSS 200, host estraneo 400, arresto regolare.
- Backend: 43 test mirati superati; contatore concorrente con quattro processi, 12 invii ammessi su 40. Prova simulata di registrazione ritardata, DNS negativo, risposta login/CSS e SIGTERM.
- Frontend: Chromium su telefono simulato e desktop con passaggio IT/EN, login, voti, validazione, dashboard e classifica, account. Controllo traduzione, tastiera, overflow e JavaScript superato. Catalogo compilato con `pybabel compile -d locale -D django -l en`.
- Lead: Django check e verifica migrazioni verdi, suite seriale 236 test superata, 43 test mirati ripetuti dopo le ultime modifiche backend. Una prova parallela precedente ha presentato un errore intermittente di Versus, superato isolatamente e nella suite seriale. Collaudo HTTPS pubblico reale con SQLite sintetico riuscito dopo propagazione DNS (login italiano, inglese, CSRF, autenticazione, account, CSS), arresto regolare. Tentativi precedenti hanno osservato NXDOMAIN e provisioning HTTP 429; il lanciatore gestisce entrambi.

Il database della partita reale è rimasto intatto. Il tunnel di prova è stato chiuso. Rimane il test con gli amici su un dispositivo fisico. PostgreSQL e hosting permanente sono fuori da questo collaudo. Il [README](../README.md) contiene la procedura di avvio e recupero account. Ulteriori motivazioni nel [rapporto di stato](../docs/status_report.md).
