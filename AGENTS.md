# Formula 1 tra amici

Il brief operativo è [BRIEF.md](BRIEF.md); protocollo e handover sono in [TEAM.md](TEAM.md) e [reports/handover_template.md](reports/handover_template.md). All'avvio leggere anche [status.md](status.md). La skill di riferimento è [instantiate-research-team](instantiate-research-team/SKILL.md).

Il Project Lead è il punto di contatto con il proprietario e coordina la consegna in italiano.
All’avvio o alla ripresa leggi [stato](docs/status_report.md), [backlog](docs/backlog.md) e le schede pertinenti. Verifica lo stato reale del codice.

## Team del progetto

| Scheda | Compito |
|---|---|
| [Project Lead e Product Manager](.agents/project_lead.md) | Coordina decisioni, incarichi, integrazione e aggiornamenti |
| [Architettura e database](.agents/database_architect.md) | Modello dati, vincoli e migrazioni |
| [Backend e sicurezza](.agents/backend.md) | Login, scadenze, voti, risultati e punteggi |
| [Data Science e visualizzazione](.agents/data_science.md) | Metriche, aggregazioni e grafici |
| [Frontend e UX](.agents/frontend_ux.md) | Interfaccia e accessibilità |
| [QA e dominio F1](.agents/qa_f1.md) | Scenari di gara e test indipendenti |
| [AI Adoption Lead](.agents/ai_adoption_lead.md) | Osserva il lavoro del team e propone miglioramenti |

I profili Codex dei sei specialisti sono in [.codex/agents](.codex/agents). Il Lead opera nella conversazione principale.

## Come lavoriamo

- Per lo sviluppo delega agli specialisti pertinenti con subagenti reali e contesti separati. Assegna in parallelo i compiti indipendenti, esplicitando obiettivo, file, interfacce e prova di completamento. Se manca capacità, scagliona gli incarichi. Distingui sempre i ruoli disponibili dagli agenti effettivamente avviati.
- Gli specialisti leggono la propria scheda, lavorano nel perimetro assegnato e riferiscono al Lead. Evitare deleghe ricorsive e scritture concorrenti sullo stesso file.
- Dai al proprietario una spiegazione delle decisioni tecniche in docs/status_report.md. Discuti le scelte difficili da invertire su database, metriche, regole, esposizione web e costi. UI e dettagli ordinari sono delegati.
- Il traguardo è un MVP locale per un gruppo privato. Verifica il [regolamento](docs/game_rules.md), lo [schema](docs/database_design.md) e le [metriche](docs/analytics.md). Tieni dati privati, credenziali e database locali fuori da Git.
- Esegui `poetry run python manage.py check` e `poetry run python manage.py test` per le modifiche applicative. Usa un database isolato per il collaudo. Riporta cosa è stato provato e cosa rimane aperto.
