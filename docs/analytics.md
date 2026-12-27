# Dashboard della lega · MVP

La prima versione mostra grafici fissi per la lega selezionata. Il server verifica l’iscrizione prima di leggere i dati. Aggregati e cache escludono le scelte degli altri utenti fino alla chiusura del relativo pronostico.

## Cosa mostrare

| Domanda | Grafico e metrica |
|---|---|
| Chi sta recuperando? | Una linea per giocatore, con la propria in evidenza. Somma progressiva dei punti ufficiali per GP in ordine di gara. Un weekend a zero lascia la linea piatta. |
| Dove indovino di più? | Quattro barre personali per pole Q3, P1, P2 e P3. Precisione = centri esatti / pronostici valutabili. Mostrare anche la frazione e la partecipazione, per esempio 4/10 centri (40%) e 10/12 occasioni giocate. Senza pronostici valutabili mostrare «nessun dato». |
| Quali piloti scegliamo di più? | Barre ordinate per numero di scelte. Un pilota scelto per pole e P1 riceve due voti. Vale solo l’ultima versione accettata di ogni pronostico. |
| Quali piloti ci hanno fatto guadagnare di più? | Barre ordinate per punti di gioco attribuiti a ciascun pilota, sommati tra gli iscritti alla lega. |
| Quanto offriva ciascun pilota e come mi confronto con il gruppo? | Istogramma verticale con modalità Totali, Per scelta e Tick, in ordine decrescente di potenziale. La barra nel colore della squadra indica il potenziale, la sovrapposizione della stessa larghezza, in una tonalità vicina ma distinta del colore squadra (tinta leggermente ruotata verso il blu-viola e più scura; più chiara solo se la squadra è già molto scura), la media del gruppo e la tacca orizzontale nera il valore personale. Mostrare le sigle dei piloti. |
| Quale pilota è il migliore amico di ciascuno? | Una riga per giocatore: il pilota che gli ha attribuito più punti. Spareggio: più scelte, poi cognome in ordine alfabetico. Posizioni condivise a pari punti e numero di scelte indicato. |
| Quanto ho guadagnato con ciascun pilota? | Tabella «Migliori amici» nella pagina personale «I miei piloti», visibile solo al titolare: per pilota scelte, punti base, bonus attribuiti e totale, solo su sessioni chiuse con esito ufficiale. La somma coincide con il totale in classifica. |
| Quanti punti base o tick ho perso per pilota? | Seconda tabella personale con selettore Punti/Tick. Sottrarre i punti base o i tick effettivamente ottenuti dal rispettivo potenziale. Mostrare solo le differenze positive, in ordine decrescente. |
| Quanto prima votiamo? | Istogrammi sovrapposti, un profilo per giocatore, con intervalli comuni e percentuale dei suoi invii per intervallo. In legenda mostrare anche il numero di invii. |

Nei grafici compare solo chi ha almeno un pronostico in una sessione chiusa della stagione: un iscritto che non ha mai votato (per esempio il gestore) resta in classifica ma non nei grafici, e al posto della propria precisione vede «Nessun pronostico in questa stagione». Per precisione, partecipazione e scelte contano le occasioni valide con esito ufficiale dall’inizio della stagione, anche per chi si iscrive a stagione iniziata. Un’assenza riduce solo la partecipazione. Un errore riduce la precisione. Separare le sessioni in attesa ed escludere quelle annullate. Non divulgare voti o tempi di invio prima della chiusura. Il Versus mostra le liste dei piloti basandosi solo sui dati già pubblici.

## Attribuzione dei punti ai piloti

Ogni posizione esatta assegna al pilota scelto 5 punti per la pole Q3 valida, 2 per P1, 3 per P2 e 4 per P3. Con il podio interamente esatto, dividere i 6 punti aggiuntivi in parti uguali tra i tre piloti. Se è esatta anche la pole, attribuire gli ultimi 5 punti del bonus weekend così: 2 al poleman e 1 a ciascuna delle tre posizioni del podio. Se lo stesso pilota è scelto per pole e podio, somma entrambe le quote. Si ottengono così 15 punti per il podio completo e 25 complessivi con la pole. La ripartizione serve solo all’analisi.

Con le regole 2027 e 27bis i 6 punti del podio esatto si dividono allo stesso modo, 2 a ciascuno dei tre piloti, e non esiste il bonus weekend. Il guadagno di posizioni sta nella colonna Bonus, va al pilota che lo ha ottenuto e non aggiunge tick. Punti potenziali e persi restano sui soli punti base. Formula in [game_rules](game_rules.md).

**Esempio.** Anna indovina la pole di NOR e il podio NOR, LEC, VER. NOR genera 7 punti per la pole e 5 per la vittoria, LEC 6 e VER 7. Il totale di Anna è 12 + 6 + 7 = 25. La coppia Anna–NOR vale 12 punti su due scelte.

## Classifica

Colonne Pole e Gara con i soli punti base, Bonus con podio perfetto e weekend perfetto, Totale come somma. La propria riga è evidenziata senza etichette. Il dettaglio per weekend mostra solo la stagione visualizzata e i weekend con almeno una sessione chiusa, in ordine di round decrescente: il più recente è aperto, i precedenti sono a tendina.

**Migliori punteggi** — Riquadro a lato della classifica con i punteggi più alti di un giocatore in un singolo GP della stagione, con le regole selezionate. Ha al massimo tante righe quanti sono i giocatori in classifica, DNF compresi: giocatore, GP, Pole, Gara, Bonus e Totale. Lo stesso giocatore può comparire più volte. A pari punti la posizione è condivisa e precede il GP disputato prima, poi il nome. I punteggi a zero sono esclusi. Tra 740 e 1100 px di larghezza mostra solo il totale; sotto i 740 px passa sotto la classifica.

## Viste aggiunte su richiesta del proprietario

- **Punti cumulati** — Colore stabile per giocatore secondo l'ordine di iscrizione, palette verificata per contrasto e daltonismo; la propria linea è più spessa e in primo piano. La legenda permette di nascondere e mostrare le linee ("Mostra tutti").
- **Per scelta** — In «Punti per pilota» e «Migliori amici» un interruttore mostra la media punti/scelte con una cifra decimale, sempre accanto al numero di scelte. Ordine: media, poi scelte, poi cognome. In Migliori amici ogni giocatore mostra il pilota con la media più alta; righe ordinate per media, poi scelte, poi nome.
- **Hit rate** — In «Punti per pilota» e «Migliori amici», 100 × tick ottenuti / numero di scelte valutate. Un tick per un centro esatto e un solo tick aggiuntivo se la scelta contribuisce ad almeno un bonus, anche quando contribuisce a entrambi. Due tick per una scelta valgono 200%; una scelta esatta senza bonus vale 100%. Una pole e una P1 perfette dello stesso pilota in un weekend perfetto valgono 4 tick su 2 scelte (200%). Scelte di sessioni aperte, annullate o in attesa di risultato escluse. Le barre sono normalizzate al 100% rispetto all’Hit rate più alto visualizzato; le percentuali numeriche restano effettive e possono superare il 100%. Nei Migliori amici si seleziona per ogni giocatore il pilota con l’Hit rate più alto; in caso di parità più scelte, poi cognome. Le righe sono ordinate per Hit rate, scelte e nome del giocatore, con posizione condivisa a pari Hit rate.
- **Classifica** — Oro, argento e bronzo per le posizioni 1–3, stessa medaglia a pari merito, nessuna medaglia a 0 punti. Colonne ordinabili. Nei punti per weekend i giocatori sono ordinati per punti del weekend, a parità per nome.
- **Pronostici della lega** — Dopo la riga del risultato compare la riga di chi guarda, evidenziata.

Le definizioni delle metriche della dashboard sono raccolte in spiegazioni a scomparsa individuali per ciascuna scheda; valori, stato dei dati e partecipazione rimangono visibili.

## Punti potenziali e persi

Per ogni pilota sommare i punti base delle posizioni ufficiali nelle sessioni chiuse e non annullate della stagione selezionata. Se il pilota ottiene la pole e arriva primo nella stessa gara, vale 7 punti potenziali. Nell’istogramma includere tutte le iscrizioni dei piloti della stagione, anche con zero punti; a pari punti ordinare per cognome. Il colore rappresenta la squadra dell'iscrizione più recente nella stagione. Calcolare separatamente i punti persi del giocatore sottraendo i punti base della tabella personale esistente. Una rettifica aggiorna entrambi i valori.

La modalità Tick usa la definizione dell’Hit rate. Un risultato esatto offre un tick, più un solo tick bonus quando sarebbe possibile ottenere il relativo bonus. Un podio ufficiale completo offre due tick per ciascuna posizione; la pole offre due tick se anche il podio completo è ufficiale, altrimenti uno. I tick persi sono i tick potenziali meno i tick effettivamente ottenuti dal titolare. In entrambe le modalità della tabella personale mostrare solo i piloti con perdita positiva, ordinati per perdita decrescente e cognome. I totali si riferiscono a tutti i piloti della stagione, inclusi quelli nascosti perché con perdita nulla. I punti di gioco e i bonus conservano la ripartizione approvata.

Nell’istogramma, le modalità Totali e Tick mostrano tre valori sulla stessa scala, definita dal massimo potenziale della metrica visualizzata. La media del gruppo è la somma dei punti base o tick ottenuti per quel pilota, divisa per il numero di giocatori della lega con almeno un pronostico chiuso nella stagione, compresi quelli che non hanno ottenuto niente con il pilota. Senza giocatori in questo insieme la media è assente. Il valore personale è quello del titolare collegato e usa la stessa metrica. Le altezze e la posizione della tacca usano la media prima dell’arrotondamento; i valori mostrati della media sono arrotondati a una cifra decimale. Esempio: 85 punti potenziali, media 28,7 (258/9) e 30 punti base personali.

La modalità Per scelta dell’istogramma usa i soli punti base, con il regolamento selezionato. Per il pilota $d$ siano $P_d$ i punti potenziali, $T_d$ le posizioni ufficiali ottenute (pole, P1, P2, P3), $B_{i,d}$ i punti guadagnati dal giocatore $i$ e $N_{i,d}$ le sue scelte valutate:

$$\text{potenziale}_d = \frac{P_d}{T_d} \qquad \text{media gruppo}_d = \frac{\sum_i B_{i,d}}{\sum_i N_{i,d}} \qquad \text{tu}_d = \frac{B_{tu,d}}{N_{tu,d}}$$

Con $T_d = 0$ il potenziale è 0. Un pilota mai scelto non ha valore («—»), diverso da zero. La media del gruppo e il valore personale possono superare il potenziale, per esempio scegliendo il pilota solo quando fa la pole: la scala parte dal massimo dei tre valori. Esempio: 14 punti in 4 posizioni valgono 3,5; 10 punti in 5 scelte valgono 2,0. La tabella personale dei punti persi conserva le sole modalità Punti e Tick.

## Previsto e reale per pilota

Due grafici con lo stesso menu del pilota. Contano solo i podi chiusi, non annullati e con risultato ufficiale, della stagione e della lega selezionate, in cui il pilota ha corso. La pole è esclusa. Il menu elenca solo i piloti che in queste gare sono arrivati sul podio almeno una volta, o che almeno un giocatore della lega, titolare compreso, ha messo sul podio; i voti di gare aperte o senza risultato non contano. Per la gara $r$, $t_r$ è la posizione vera e $p_{i,r}$ quella prevista dal giocatore $i$: valgono 1, 2, 3, oppure 4 («4+») fuori dal podio. $R_i$ sono le gare votate da $i$. Il gruppo $G$ sono gli altri giocatori, senza il titolare.

Quando è arrivato (x = posizione vera):

$$y_{tu}(x)=\operatorname{media}\{p_{tu,r} : r\in R_{tu},\ t_r=x\} \qquad y_{gruppo}(x)=\operatorname{media}\{p_{i,r} : i\in G,\ r\in R_i,\ t_r=x\}$$

Quando lo avevi messo (x = previsione del titolare):

$$y_{realtà}(x)=\operatorname{media}\{t_r : r\in R_{tu},\ p_{tu,r}=x\} \qquad y_{gruppo}(x)=\operatorname{media}\{p_{i,r} : i\in G,\ r\in R_i\cap R_{tu},\ p_{tu,r}=x\}$$

Le barre dietro le curve sono la distanza assoluta media tra previsione e posizione vera, sulle stesse osservazioni del punto corrispondente:

$$D(x)=\operatorname{media}\,|p_{i,r}-t_r|$$

Per il titolare è anche la distanza media da x in entrambi i grafici. Per il gruppo nel secondo grafico è l'errore rispetto alla posizione vera, non rispetto alla previsione del titolare: scelta del proprietario. Serve perché la media delle posizioni compensa errori opposti: un punto può stare sulla diagonale senza alcuna previsione esatta. Il massimo è 3 con posizione vera 1 o 4+, 2 con 2 o 3. Gli assi partono da 0: le barre poggiano su y = 0 e la loro altezza si legge sull'asse y, senza numero in cima. Il valore resta nella finestra e nella tabella.

Entrambe le curve partono da un punto (0,0) di solo disegno: non è un'osservazione e non entra nei calcoli. L'interruttore `ORIGIN` in `game/static/game/positions.js`, messo a `false`, ripristina gli assi da 0,6, le curve senza origine e i numeri sulle barre.

L'area dei cerchi è proporzionale al numero di gare con almeno un'osservazione, con la stessa scala nei due grafici. «Esatte» conta le previsioni uguali alla posizione vera. Un valore mai osservato non ha punto. La curva è una cubica monotona: passa per i punti, origine compresa, e non crea massimi o minimi nuovi. La diagonale è la previsione perfetta. Agli estremi 1 e 4+ l'errore è possibile in una sola direzione, quindi le medie tendono verso il centro anche senza un'abitudine sbagliata.

## Anticipo del voto

Calcolare in UTC la differenza tra la scadenza effettiva del pronostico e l’orario dell’ultimo salvataggio accettato dal server. Conservare entrambi gli istanti. Un podio vale un invio anche se contiene tre scelte. Includere solo pronostici chiusi e validi. Un invio alla scadenza è respinto.

Le fasce proposte in minuti sono (0, 5], (5, 15], (15, 60], (60, 360], (360, 1440] e oltre 1440. Ogni limite superiore è incluso. Usare fasce di uguale larghezza visiva, etichettate come categorie. Un giocatore senza invii non ha una distribuzione.

Il foglio 2026 non contiene orari di invio. Escludere gli istanti sconosciuti e indicare la copertura temporale. Usare un identificativo di invio comune per la coppia pole e podio di Monaco, così un solo salvataggio congiunto produce una sola osservazione. Conservare il primo invio oltre all'ultima modifica per poter misurare in futuro entrambe le abitudini.

## Verifiche di accettazione

- Con due giocatori e due GP, l’ultimo valore di ogni linea coincide con la classifica. Per ogni giocatore la somma dei punti per pilota coincide con il suo totale.
- Nell’esempio, una rettifica che scambia P2 e P3 lascia ad Anna 7 punti, tutti di NOR. Ripetere il calcolo non modifica i totali né duplica le scelte.
- Modificare un podio da 20 a 5 minuti prima della chiusura produce un solo invio nella prima fascia. Le percentuali di ciascun giocatore con invii sommano al 100% prima degli arrotondamenti.
- Prima della chiusura aggiungere un voto non cambia i grafici degli amici. Un utente esterno non può consultarli neanche tramite URL diretto.

## Confronto tra regolamenti stagionali

Il selettore Regole applica il regolamento prescelto a tutte le metriche basate sui punti, comprese classifica, cumulata, punti per pilota, medie, Migliori amici e punti potenziali e persi. Il conteggio di scelte, centri, tick e anticipi conserva il significato già approvato. Le stagioni archiviate includono soltanto i giocatori con pronostici storici; un iscritto che non vi ha giocato può consultare le statistiche del gruppo, senza valore personale, occasioni o perdite attribuite.

## Iscrizioni stagionali e DNF

La classifica delle stagioni aperte include gli iscritti attivi, con il gestore, e mostra i ritirati in fondo con DNF al posto della posizione. I ritirati non occupano gradini di classifica e non ricevono medaglie. Conservano punti, osservazioni, grafici e confronti già maturati. Le statistiche aggregate continuano a includere le loro scelte pubbliche. Gli iscritti alla lega che non hanno mai aderito alla stagione non entrano nella classifica né nei denominatori personali e consultano i dati di gruppo. Le medie dei piloti restano calcolate sui giocatori con almeno un pronostico chiuso. I ritirati che rientrano recuperano la posizione determinata dai punti conseguiti. Le stagioni archiviate conservano le iscrizioni storiche, con il gestore incluso se ha votato.
