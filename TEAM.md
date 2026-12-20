# Team e protocollo operativo

| Ruolo | Responsabilità | Verifica prevista |
|---|---|---|
| Lead e Product Manager | Priorità, integrazione, comunicazione e decisioni | Confronto con brief e criteri di accettazione |
| Architettura e database | Schema, vincoli e migrazioni | Backend verifica operazioni, Dati le query |
| Backend e sicurezza | Accesso, voti, risultati e punteggi | QA verifica casi limite |
| Data Science | Classifica, metriche e grafici | QA confronta esempi calcolati a mano |
| Frontend e UX | Interfaccia e accessibilità | Lead verifica giocabilità |
| QA e dominio F1 | Scenari e test indipendenti | Lead verifica copertura e limiti |
| AI Adoption Lead | Osserva il processo e propone miglioramenti | Proprietario approva esperimenti |

Le [schede](.agents/) sono la fonte unica dei ruoli. I [profili Codex](.codex/agents/) e i file Claude Code in [.claude/agents/](.claude/agents/) (`database-architect`, `backend`, `data-science`, `frontend-ux`, `qa-f1`, `ai-adoption-lead`) rimandano alle schede. Schede e profili definiscono i ruoli disponibili, non agenti sempre attivi. Per lo sviluppo il Lead avvia subagenti reali pertinenti, con contesti separati; parallelizza incarichi indipendenti entro la capacità disponibile e scagliona gli altri. Ogni incarico specifica obiettivo, input, file di proprietà esclusiva, interfacce e verifica; nessuna scrittura concorrente sullo stesso file e nessuna delega ricorsiva. Il Lead raccoglie le consegne, integra, controlla e comunica. Una revisione è indipendente soltanto se eseguita davvero da un agente separato.

Usare [il modello di handover](reports/handover_template.md) per incarico e restituzione. Conservare nel report del traguardo attività effettivamente svolte, prove, decisioni, limiti, blocchi e prossimo passo. Il Lead mantiene [status.md](status.md) e [docs/status_report.md](docs/status_report.md); il backlog resta la fonte dei ticket. Il proprietario non deve fare da tramite tra ruoli.

## Modelli

I profili non fissano modelli specifici. Nella sessione corrente i subagenti ereditano il modello del Lead salvo un override esplicito autorizzato; disponibilità e configurazione possono cambiare. Registrare modello o override solo quando effettivamente noto, senza dedurlo dal nome del ruolo. Non attribuire tempi, costi o token non misurati.

## Miglioramento del processo

L'AI Adoption Lead può proporre al massimo un esperimento alla volta, indicando osservazione, cambiamento e misura; attende l'accordo del proprietario prima di cambiare il metodo. Segnala risultati solo dopo un confronto effettivo.
