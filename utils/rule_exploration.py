"""Posizioni guadagnate o perse dai piloti a podio, per simulare i bonus 2027, e posizione in FP3 di chi fa la pole.

Legge gruppo.sqlite3 in sola lettura. Le gare annullate o senza griglia non compaiono.
Le FP3 vengono da OpenF1 e restano in database_2026_test/fp3_openf1.json: si scaricano solo i GP mancanti.
"""
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

PROJECT = Path(__file__).resolve().parent.parent
DB = PROJECT / "gruppo.sqlite3"
YEARS = (2025, 2026)
PUNTI_2026 = {1: 2, 2: 3, 3: 4}  # punti per la posizione esatta, come RULES['2026'] in game/scoring.py
PUNTI_2027 = {1: 2, 2: 3, 3: 4}  # come RULES['2027']; il bonus è pari alle posizioni guadagnate
LIMITE = 20  # guadagno massimo considerato
POSTI = 22  # posti in griglia nel 2026: chi arriva 3° può guadagnare al massimo 19 posizioni
# Prior dei punti attesi: gaussiana sul guadagno. PRIOR_GP più alto = curve più lisce e meno legate ai casi osservati.
PRIOR_GP = 20  # quante gare vale, contro le 46 osservate
PRIOR_CENTRO = 0  # in media si arriva dove si parte
PRIOR_SIGMA = 2  # posizioni
# Ogni caso osservato diventa una gaussiana centrata sul suo guadagno k, larga CASO_SIGMA + CASO_CRESCITA * |k|:
# stretta vicino a 0, dove i casi sono molti, e larga per le rimonte rare.
CASO_SIGMA = 0.4
CASO_CRESCITA = 0.15
COLORI = {1: "#257de0", 2: "#f47230", 3: "#00b894"}  # posizione di arrivo
OPENF1 = "https://api.openf1.org/v1"
FP3_CACHE = PROJECT / "database_2026_test" / "fp3_openf1.json"  # cartella fuori da Git
COLORI_ANNO = {2025: "#257de0", 2026: "#f47230"}
PASSO_DISTACCO = 0.1  # secondi, larghezza delle barre del distacco

QUERY = """
SELECT s.year AS anno, w.round_no AS round, w.name AS gp,
       CAST(substr(r.slot, 2) AS INTEGER) AS arrivo, d.code AS pilota, g.position AS partenza
FROM game_sessionresult r
JOIN game_resultversion v ON v.id = r.version_id AND v.official
JOIN game_session x ON x.id = v.session_id AND x.kind = 'race' AND NOT x.cancelled
JOIN game_weekend w ON w.id = x.weekend_id
JOIN game_season s ON s.id = w.season_id
JOIN game_sessionentry e ON e.id = r.entry_id
JOIN game_driver d ON d.id = e.driver_id
LEFT JOIN game_gridposition g ON g.entry_id = e.id
WHERE r.slot IN ('P1', 'P2', 'P3')
  AND EXISTS (SELECT 1 FROM game_gridposition h WHERE h.session_id = x.id)
"""


def load(years=YEARS):
    """Tre tabelle con una riga per GP e colonne 1, 2, 3 (posizione di arrivo):
    pilota, posizione di partenza, posizioni guadagnate (+) o perse (-)."""
    conn = sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    try:
        rows = pd.read_sql_query(QUERY, conn)
    finally:
        conn.close()
    rows = rows[rows["anno"].isin(years)]
    # Int64 ammette <NA>: un pilota a podio senza posto in griglia (pit lane).
    rows["partenza"] = rows["partenza"].astype("Int64")
    table = rows.pivot(index=["anno", "round", "gp"], columns="arrivo")
    podi, partenze = table["pilota"], table["partenza"]
    guadagni = partenze.sub(pd.Series(partenze.columns, index=partenze.columns), axis="columns")
    return podi, partenze, guadagni


def boxplot_guadagni(podi, partenze, guadagni):
    """Una scatola per posizione di arrivo; ogni punto sotto è un pilota a podio in un GP."""
    fig = go.Figure()
    for arrivo in guadagni.columns:
        dati = pd.DataFrame({
            "guadagno": guadagni[arrivo], "pilota": podi[arrivo], "partenza": partenze[arrivo],
        }).dropna().reset_index()
        x = dati["guadagno"].astype(int)
        colore = COLORI[arrivo]
        # Baffi fino a 1,5 volte la scatola; i valori estremi li mostrano già i punti sotto.
        fig.add_box(
            x=x, y0=arrivo, orientation="h", boxpoints="outliers", marker_opacity=0, width=0.3, whiskerwidth=0.5,
            line=dict(color=colore, width=2), hoverinfo="skip",
        )
        # I guadagni sono interi: i punti uguali si affiancano in file da 6 centrate sul valore.
        ordine = x.groupby(x).cumcount()
        riga, colonna = ordine // 6, ordine % 6
        in_riga = (x.groupby(x).transform("size") - riga * 6).clip(upper=6)
        fig.add_scatter(
            x=x + (colonna - (in_riga - 1) / 2) * 0.15, y=arrivo + 0.24 + riga * 0.06, mode="markers",
            marker=dict(color=colore, size=8, line=dict(color="white", width=1)),
            customdata=dati[["gp", "anno", "pilota", "partenza", "guadagno"]].astype(object).to_numpy(),
            hovertemplate="<b>%{customdata[2]}</b> · %{customdata[0]} %{customdata[1]}<br>"
                          f"Partenza %{{customdata[3]}}° → arrivo {arrivo}°<br>"
                          "Guadagno: %{customdata[4]:+d}<extra></extra>",
        )
    fig.add_vline(x=0, line=dict(color="#666666", width=1, dash="dot"))
    fig.update_layout(
        template="plotly_white", showlegend=False, height=640, hovermode="closest",
        font=dict(color="#191919", size=14), margin=dict(l=90, r=30, t=90, b=60),
        title=dict(text="Posizioni guadagnate dai piloti a podio<br>"
                        f"<sup>{len(guadagni)} GP · ogni punto è un pilota · scatola: metà centrale dei casi, "
                        "linea interna: mediana</sup>"),
        hoverlabel=dict(bgcolor="white", font_color="#191919"),
    )
    tacche = list(range(-2, 21, 2))
    fig.update_xaxes(title="Posizioni perse (−) o guadagnate (+) dalla partenza", gridcolor="#e7e7e7", zeroline=False,
                     tickvals=tacche, ticktext=[f"{t:+d}".replace("-", "−") if t else "0" for t in tacche])
    fig.update_yaxes(range=[3.65, 0.75], showgrid=False, zeroline=False, tickvals=list(guadagni.columns),
                     ticktext=[f"{arrivo}° posto" for arrivo in guadagni.columns])
    return fig


def probabilita(guadagni):
    """Frequenza osservata (0-1) per posizione di arrivo: |guadagno| = 0, = 1, >= 2."""
    distanza = guadagni.abs()
    return pd.DataFrame({
        "Posizione iniziale mantenuta (0)": (distanza == 0).sum() / distanza.count(),
        "Guadagno/perdita di 1": (distanza == 1).sum() / distanza.count(),
        "Guadagno/perdita di 2 o più": (distanza >= 2).sum() / distanza.count(),
    }).astype(float)


def posteriori(guadagni, limite=LIMITE, livello=0.0, campioni=200_000):
    """Distribuzione a posteriori del guadagno per ogni posizione di arrivo (Dirichlet-multinomiale).

        media(k) = (casi(k) + PRIOR_GP * G(k)) / (GP osservati + PRIOR_GP)

    casi(k) è la somma delle gaussiane dei casi osservati, ognuna con somma 1 sui valori possibili.
    I casi così distribuiti sono frazionari, quindi l'intervallo credibile è approssimato.
    G è una gaussiana con centro PRIOR_CENTRO e ampiezza PRIOR_SIGMA, normalizzata sui valori possibili:
    da 1 - arrivo (partenza dalla pole) a POSTI - arrivo (ultimo posto), entro limite.
    Il prior pesa come PRIOR_GP gare immaginarie distribuite secondo G.
    Una riga per (arrivo, guadagno) con gp = casi osservati, media e intervallo [basso, alto], in frazione 0-1.
    """
    rng = np.random.default_rng(2027)
    righe = []
    for arrivo in guadagni.columns:
        valori = np.arange(1 - arrivo, min(limite, POSTI - arrivo) + 1)
        serie = guadagni[arrivo].dropna().astype(int)
        if not serie.isin(valori).all():
            raise ValueError(f"{arrivo}° posto: guadagni fuori dall'intervallo {valori[0]}..{valori[-1]}, alzare LIMITE o POSTI.")
        gaussiana = np.exp(-((valori - PRIOR_CENTRO) / PRIOR_SIGMA) ** 2 / 2)
        pesi = PRIOR_GP * gaussiana / gaussiana.sum()
        totale = len(serie) + PRIOR_GP
        osservati = serie.to_numpy()[:, None]
        nuclei = np.exp(-((valori - osservati) / (CASO_SIGMA + CASO_CRESCITA * np.abs(osservati))) ** 2 / 2)
        casi = (nuclei / nuclei.sum(axis=1, keepdims=True)).sum(axis=0)
        for valore, caso, peso in zip(valori.tolist(), casi, pesi):
            gp = int((serie == valore).sum())
            # Ogni componente di una Dirichlet è una Beta: i quantili si stimano per simulazione.
            estratti = rng.beta(caso + peso, totale - caso - peso, campioni)
            basso, alto = np.quantile(estratti, [(1 - livello) / 2, (1 + livello) / 2])
            righe.append((arrivo, valore, gp, (caso + peso) / totale, basso, alto))
    return pd.DataFrame(righe, columns=["arrivo", "guadagno", "gp", "media", "basso", "alto"]).set_index(
        ["arrivo", "guadagno"])


def curva_monotona(x, y, passi=20):
    """Cubica monotona (Fritsch-Carlson) tra punti distanti 1: non crea picchi nuovi."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    pendenza = np.diff(y)
    prima, dopo = pendenza[:-1], pendenza[1:]
    tangente = np.zeros_like(y)
    concordi = prima * dopo > 0
    tangente[1:-1][concordi] = 2 * prima[concordi] * dopo[concordi] / (prima + dopo)[concordi]
    t = np.arange(passi) / passi
    curva = (np.outer(y[:-1], 2 * t**3 - 3 * t**2 + 1) + np.outer(tangente[:-1], t**3 - 2 * t**2 + t)
             + np.outer(y[1:], 3 * t**2 - 2 * t**3) + np.outer(tangente[1:], t**3 - t**2))
    return np.append(np.add.outer(x[:-1], t).ravel(), x[-1]), np.append(curva.ravel(), y[-1])


def aggiungi_punti_attesi(fig, guadagni, limite, segno, row):
    """Punti attesi per ogni scelta: tratteggio senza bonus, linea piena con i bonus.

    Alla creazione i due profili coincidono; il pannello li aggiorna quando cambiano punti base o bonus.
    """
    stima = posteriori(guadagni, limite, livello=0.95)
    for arrivo in guadagni.columns:
        dati, punti = stima.loc[arrivo], PUNTI_2026[arrivo]
        attesi = dati["media"] * punti
        x, y = curva_monotona(dati.index, attesi)
        comune = dict(legendgroup=str(arrivo), showlegend=False)
        linea = dict(x=x, y=y, mode="lines", hoverinfo="skip", **comune)
        fig.add_scatter(line=dict(color=COLORI[arrivo], width=1.5, dash="dash"), meta=dict(tipo="base", arrivo=int(arrivo)),
                        **linea, row=row, col=1)
        fig.add_scatter(line=dict(color=COLORI[arrivo], width=2.5), meta=dict(tipo="bonus", arrivo=int(arrivo)),
                        **linea, row=row, col=1)
        fig.add_scatter(
            x=dati.index, y=attesi, mode="markers", meta=dict(tipo="punti", arrivo=int(arrivo)),
            marker=dict(color=COLORI[arrivo], size=8, line=dict(color="white", width=1)),
            customdata=[[segno[k], arrivo + k, punti * d.media, 100 * d.media, 100 * d.basso, 100 * d.alto, int(d.gp)]
                        for k, d in dati.iterrows()],
            hovertemplate=f"<b>P{arrivo} · chi parte %{{customdata[1]}}° (guadagno %{{customdata[0]}})</b><br>"
                          "Con i bonus: %{y:.2f} punti attesi<br>Senza bonus: %{customdata[2]:.2f}<br>"
                          "Probabilità: %{customdata[3]:.1f}% (95%: %{customdata[4]:.1f}–%{customdata[5]:.1f}%)<br>"
                          f"Osservati: %{{customdata[6]}} GP su {len(guadagni)}<extra></extra>",
            row=row, col=1, **comune)


def istogramma_guadagni(podi, guadagni, limite=LIMITE):
    """Numero di GP per ogni guadagno, una barra per posizione di arrivo.
    Sopra, i punti attesi per ogni scelta; sotto, le probabilità osservate."""
    valori = list(range(1 - max(guadagni.columns), limite + 1))
    segno = {v: f"{v:+d}".replace("-", "−") if v else "0" for v in valori}
    fig = make_subplots(rows=3, cols=1, row_heights=[0.42, 0.42, 0.16], vertical_spacing=0.09,
                        specs=[[{"type": "xy"}], [{"type": "xy"}], [{"type": "table"}]],
                        subplot_titles=["Punti attesi per ogni scelta: linea piena con i bonus, tratteggio senza",
                                        "Casi osservati: posizioni guadagnate da chi è arrivato a podio",
                                        "Probabilità osservate"])
    for arrivo in guadagni.columns:
        serie = guadagni[arrivo].dropna().astype(int)
        conteggi, dettagli = [], []
        for valore in valori:
            gare = serie.index[serie == valore]
            nomi = [f"{podi.loc[gara, arrivo]} {gara[2]} {gara[0]}" for gara in gare]
            conteggi.append(len(nomi))
            righe = [" · ".join(nomi[i:i + 3]) for i in range(0, len(nomi), 3)]
            dettagli.append([segno[valore], 100 * len(nomi) / len(serie), "<br>".join(righe)])
        fig.add_bar(
            x=valori, y=conteggi, name=f"{arrivo}° posto", legendgroup=str(arrivo), marker_color=COLORI[arrivo], customdata=dettagli,
            hovertemplate=f"<b>{arrivo}° posto · guadagno %{{customdata[0]}}</b><br>"
                          f"%{{y}} GP su {len(serie)} (%{{customdata[1]:.0f}}%)<br>%{{customdata[2]}}<extra></extra>",
            row=2, col=1,
        )
    aggiungi_punti_attesi(fig, guadagni, limite, segno, row=1)
    tabella = probabilita(guadagni)
    fig.add_table(
        header=dict(values=["Arrivo", *tabella.columns], fill_color="#f0f0ee", align="left", height=28),
        cells=dict(values=[[f"{arrivo}° posto" for arrivo in tabella.index],
                           *[[f"{100 * valore:.0f}%" for valore in tabella[nome]] for nome in tabella.columns]],
                   fill_color="white", line_color="#e7e7e7", align="left", height=28),
        columnwidth=[1, 2, 2, 2], row=3, col=1,
    )
    fig.update_layout(
        template="plotly_white", separators=",.", barmode="group", bargap=0.2, bargroupgap=0.08, height=1080, hovermode="closest",
        font=dict(color="#191919", size=14), margin=dict(l=70, r=30, t=80, b=20),
        legend=dict(orientation="h", x=1, xanchor="right", y=1.03, yanchor="bottom"),
        hoverlabel=dict(bgcolor="white", font_color="#191919", align="left"),
    )
    fig.update_xaxes(title="Posizioni perse (−) o guadagnate (+) dalla partenza", showgrid=False, zeroline=False,
                     range=[valori[0] - 0.5, limite + 0.5], tickvals=valori, ticktext=list(segno.values()))
    fig.update_yaxes(gridcolor="#e7e7e7", zerolinecolor="#b0b0b0")
    fig.update_yaxes(title="Numero di GP", row=2, col=1)
    fig.update_yaxes(title="Punti attesi", rangemode="tozero", row=1, col=1)
    return fig


PANNELLO = """
<style>
  .punti { max-width: 1800px; margin: 24px auto 8px; padding: 0 24px; color: #191919; font: 14px/1.4 "Open Sans", verdana, arial, sans-serif }
  .punti h1 { margin: 0 0 4px; font-size: 21px; font-weight: 400 }
  .punti p { margin: 0 0 14px; color: #555 }
  .punti form { display: grid; justify-items: start; gap: 12px; margin-bottom: 14px }
  .punti fieldset { display: flex; flex-wrap: wrap; gap: 8px 10px; min-width: 0; margin: 0; padding: 0; border: 0 }
  .punti legend { padding: 0 0 4px; font-weight: 600 }
  .punti label { display: grid; gap: 2px; color: #555 }
  .punti input { box-sizing: border-box; width: 76px; color: #191919; padding: 7px 8px; border: 1px solid #999; border-radius: 6px; font: inherit }
  .punti .regole { display: flex; flex-wrap: wrap; gap: 8px 10px }
  .punti button { padding: 8px 14px; border: 1px solid #999; border-radius: 6px; background: white; font: inherit; cursor: pointer }
  .punti button:disabled { color: #767676; background: #f0f0ee; cursor: default }
  .punti .scorri { overflow-x: auto }
  .punti table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums }
  .punti th, .punti td { padding: 7px 5px; border: 1px solid #e7e7e7; text-align: right; white-space: nowrap }
  .punti thead th { background: #f0f0ee }
  .punti th:first-child { position: sticky; left: 0; background: #f0f0ee; text-align: left }
  .punti td small { display: block; color: #666; font-size: 11px }
  .punti td b { font-weight: 400 }
  .punti .totale { border-right: 2px solid #191919; font-weight: 700 }
  .punti td.migliore { background: #dcefe0; box-shadow: inset 0 0 0 2px #008a17 }
  .punti td.migliore b { font-weight: 700 }
  .punti td .delta { color: #00700f; font-weight: 600 }
</style>
<section class="punti">
  <h1>Punti attesi per ogni scelta</h1>
  <p>Probabilità a posteriori di indovinare (prior gaussiano da __PRIOR__ GP) × (punti base + bonus), su __GP__ GP. Riquadro verde: scelta migliore della riga;
     in verde quanto aggiunge il bonus. Totale: somma della riga su tutti i guadagni. Esclusi i bonus per podio perfetto e pole.</p>
  <form>
    <fieldset><legend>Punti</legend>__PUNTI__</fieldset>
    <fieldset><legend>Bonus</legend>__BONUS__</fieldset>
    <div class="regole">
      <button type="reset">Ripristina regole 2026</button>
      <button type="button" data-regole="2027">Ripristina regole 2027</button>
      <button type="button" data-template="salva">Salva template</button>
      <button type="button" data-template="carica" disabled>Carica template</button>
    </div>
  </form>
  <div class="scorri"><table><thead></thead><tbody></tbody></table></div>
</section>
<script>
(() => {
  const dati = __DATI__;
  const pannello = document.querySelector(".punti"), form = pannello.querySelector("form");
  const numero = new Intl.NumberFormat("it", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const segno = k => k > 0 ? `+${k}` : String(k).replace("-", "−");
  pannello.querySelector("thead").innerHTML =
    `<tr><th scope="col">Pronostico</th><th scope="col" class="totale">Totale</th>${dati.guadagni.map(k => `<th scope="col">${segno(k)}</th>`).join("")}</tr>`;
  // Stessa cubica monotona di curva_monotona() in Python, su punti distanti 1.
  function curva(y, passi = 20) {
    const d = y.slice(1).map((v, i) => v - y[i]);
    const m = y.map((_, i) => i && i < d.length && d[i - 1] * d[i] > 0 ? 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]) : 0);
    const punti = d.flatMap((_, i) => Array.from({ length: passi }, (_, j) => {
      const t = j / passi, t2 = t * t, t3 = t2 * t;
      return y[i] * (2 * t3 - 3 * t2 + 1) + m[i] * (t3 - 2 * t2 + t) + y[i + 1] * (3 * t2 - 2 * t3) + m[i + 1] * (t3 - t2);
    }));
    return [...punti, y.at(-1)];
  }
  function aggiornaGrafico(attesi) {
    const grafico = document.querySelector(".plotly-graph-div");
    if (!grafico || !grafico.data) return;  // non ancora disegnato: ci pensa l'evento load
    const curve = { indici: [], y: [] }, punti = { indici: [], y: [], customdata: [] };
    grafico.data.forEach((traccia, i) => {
      if (!traccia.meta) return;
      const { tipo, arrivo } = traccia.meta, valori = attesi[arrivo];
      const gruppo = tipo === "punti" ? punti : curve;
      gruppo.indici.push(i);
      gruppo.y.push(tipo === "punti" ? valori.bonus : curva(valori[tipo]));
      // Il terzo dato della finestra è il valore senza bonus.
      if (tipo === "punti") punti.customdata.push(traccia.customdata.map((riga, k) => riga.with(2, valori.base[k])));
    });
    Plotly.restyle(grafico, { y: curve.y }, curve.indici);
    Plotly.restyle(grafico, { y: punti.y, customdata: punti.customdata }, punti.indici);
  }
  function aggiorna() {
    const perArrivo = {};
    // Casella vuota o non valida: vale 0.
    const leggi = (tipo, k) => Math.max(0, form.querySelector(`[data-${tipo}="${k}"]`).valueAsNumber || 0);
    const bonus = dati.guadagni.map(k => k > 0 ? leggi("bonus", k) : 0);
    // base e attesi hanno un valore per guadagno, null se impossibile.
    const riga = (arrivo, punti, base, attesi) => {
      const massimo = Math.max(...attesi.filter(v => v !== null));
      const celle = attesi.map((valore, i) => {
        if (valore === null) return "<td>–</td>";
        const delta = valore - base[i];
        return `<td${massimo - valore < 1e-9 ? ' class="migliore"' : ""} data-valore="${valore}"><b>${numero.format(valore)}</b>`
          + `<small>parte ${arrivo + dati.guadagni[i]}°</small>`
          + `<small class="delta">${delta > 1e-12 ? `+${numero.format(delta)}` : "&nbsp;"}</small></td>`;
      });
      const somma = valori => valori.reduce((parziale, v) => parziale + (v ?? 0), 0);
      const totale = somma(attesi), delta = totale - somma(base);
      return `<tr><th scope="row">P${arrivo} (${String(punti).replace(".", ",")} pt)</th>`
        + `<td class="totale" data-totale="${totale}">${numero.format(totale)}`
        + `<small class="delta">${delta > 1e-12 ? `+${numero.format(delta)}` : "&nbsp;"}</small></td>${celle.join("")}</tr>`;
    };
    const righe = dati.righe.map(({ arrivo, probabilita }) => {
      const punti = leggi("base", arrivo);
      const base = probabilita.map(p => p === null ? null : p * punti);
      const attesi = probabilita.map((p, i) => p === null ? null : p * (punti + bonus[i]));
      perArrivo[arrivo] = { base: base.filter(v => v !== null), bonus: attesi.filter(v => v !== null) };
      return riga(arrivo, punti, base, attesi);
    });
    pannello.querySelector("tbody").innerHTML = righe.join("");
    aggiornaGrafico(perArrivo);
  }
  window.addEventListener("load", aggiorna);
  form.addEventListener("input", aggiorna);
  form.addEventListener("reset", () => setTimeout(aggiorna));
  form.querySelector('[data-regole="2027"]').addEventListener("click", () => {
    form.querySelectorAll("[data-base]").forEach(casella => { casella.value = dati.punti2027[casella.dataset.base]; });
    form.querySelectorAll("[data-bonus]").forEach(casella => { casella.value = casella.dataset.bonus; });
    aggiorna();
  });
  // Un solo template: salvare di nuovo lo sostituisce. Resta fino alla chiusura della scheda.
  const caselle = [...form.querySelectorAll("input")], carica = form.querySelector('[data-template="carica"]');
  let template = null;
  try { template = JSON.parse(sessionStorage.getItem("template-punti")); } catch { /* memoria del browser non disponibile */ }
  if (template?.length !== caselle.length) template = null;
  carica.disabled = !template;
  form.querySelector('[data-template="salva"]').addEventListener("click", evento => {
    template = caselle.map(casella => casella.value);
    carica.disabled = false;
    try { sessionStorage.setItem("template-punti", JSON.stringify(template)); } catch { /* vale fino al ricaricamento */ }
    const bottone = evento.currentTarget;
    bottone.textContent = "Template salvato";
    setTimeout(() => { bottone.textContent = "Salva template"; }, 1500);
  });
  carica.addEventListener("click", () => {
    caselle.forEach((casella, i) => { casella.value = template[i]; });
    aggiorna();
  });
  form.addEventListener("submit", evento => evento.preventDefault());
  aggiorna();
})();
</script>
"""


def pannello_punti(guadagni, limite=LIMITE):
    """Tabella interattiva dei punti attesi: P(guadagno | arrivo) * (punti base + bonus), modificabili.

    In ogni posizione di partenza c'è un solo pilota, quindi la probabilità del guadagno k per
    l'arrivo a è quella che chi parte in a + k arrivi a.
    """
    media = posteriori(guadagni, limite)["media"].unstack()
    righe = [dict(arrivo=int(arrivo), probabilita=[None if pd.isna(p) else float(p) for p in riga])
             for arrivo, riga in zip(media.index, media.to_numpy())]
    pannello = PANNELLO.replace("__GP__", str(len(guadagni))).replace(
        "__PRIOR__", str(PRIOR_GP))
    casella = '<label>{} <input type="number" data-{}="{}" value="{}" min="0" step="0.5"></label>'
    punti = "".join(casella.format(f"P{arrivo}", "base", arrivo, valore) for arrivo, valore in PUNTI_2026.items())
    bonus = "".join(casella.format(f"+{k}", "bonus", k, 0) for k in range(1, limite + 1))
    pannello = pannello.replace("__PUNTI__", punti).replace("__BONUS__", bonus)
    return pannello.replace("__DATI__", json.dumps(dict(guadagni=[int(k) for k in media.columns], righe=righe, punti2027=PUNTI_2027)))


QUERY_POLE = """
SELECT s.year AS anno, w.round_no AS round, w.name AS gp, w.event_date AS data, d.code AS pilota
FROM game_sessionresult r
JOIN game_resultversion v ON v.id = r.version_id AND v.official
JOIN game_session x ON x.id = v.session_id AND x.kind = 'pole' AND NOT x.cancelled
JOIN game_weekend w ON w.id = x.weekend_id
JOIN game_season s ON s.id = w.season_id
JOIN game_sessionentry e ON e.id = r.entry_id
JOIN game_driver d ON d.id = e.driver_id
WHERE r.slot = 'pole'
ORDER BY s.year, w.round_no
"""


def openf1(percorso, tentativi=4):
    """Righe di OpenF1; lista vuota se non ha dati (404). Se riceve troppe richieste (429) aspetta e riprova."""
    richiesta = urllib.request.Request(f"{OPENF1}/{percorso}", headers={"User-Agent": "Mozilla/5.0"})
    for tentativo in range(1, tentativi + 1):
        time.sleep(2.5)
        try:
            with urllib.request.urlopen(richiesta, timeout=30) as risposta:
                return json.load(risposta)
        except urllib.error.HTTPError as errore:
            if errore.code == 404:
                return []
            if errore.code != 429 or tentativo == tentativi:
                raise
            attesa = errore.headers.get("Retry-After", "")
            time.sleep(min(int(attesa), 120) if attesa.isdigit() else 60)


def scarica_fp3(gare):
    """Classifica FP3 per data della gara: {"sprint": bool, "piloti": {sigla: [posizione, distacco]}}.

    Posizione e distacco sono None per chi non ha un tempo; "piloti" è vuoto se la FP3 non c'è.
    """
    cache = json.loads(FP3_CACHE.read_text(encoding="utf-8")) if FP3_CACHE.exists() else {}
    mancanti = [giorno for giorno in gare["data"] if giorno not in cache]
    for anno in sorted({giorno[:4] for giorno in mancanti}):
        sessioni = [s for s in openf1(f"sessions?year={anno}") if not s.get("is_cancelled")]
        for giorno in (g for g in mancanti if g.startswith(anno)):
            # Un giorno di tolleranza: OpenF1 usa l'ora UTC.
            meeting = {s["meeting_key"] for s in sessioni if s["session_name"] == "Race"
                       and abs(date.fromisoformat(s["date_start"][:10]) - date.fromisoformat(giorno)).days <= 1}
            if len(meeting) != 1:
                raise ValueError(f"GP del {giorno}: {len(meeting)} gare trovate su OpenF1.")
            weekend = [s for s in sessioni if s["meeting_key"] in meeting]
            fp3 = [s["session_key"] for s in weekend if s["session_name"] == "Practice 3"]
            piloti = {}
            if fp3:
                sigle = {d["driver_number"]: d["name_acronym"] for d in openf1(f"drivers?session_key={fp3[0]}")}
                for riga in openf1(f"session_result?session_key={fp3[0]}"):
                    con_tempo = riga["duration"] is not None and riga["position"] is not None
                    piloti[sigle[riga["driver_number"]]] = (
                        [riga["position"], riga["gap_to_leader"]] if con_tempo else [None, None])
            cache[giorno] = {"sprint": any(s["session_name"] == "Sprint" for s in weekend), "piloti": piloti}
            FP3_CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return cache


def load_pole(years=YEARS):
    """Una riga per GP con pole ufficiale: poleman, sua posizione (Int64) e suo distacco in FP3.
    stato: "fp3", "senza tempo" (il poleman non ha un tempo), "sprint" o "senza fp3"."""
    conn = sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    try:
        pole = pd.read_sql_query(QUERY_POLE, conn)
    finally:
        conn.close()
    pole = pole[pole["anno"].isin(years)].reset_index(drop=True)
    fp3 = scarica_fp3(pole)
    righe = []
    for giorno, pilota in zip(pole["data"], pole["pilota"]):
        gp = fp3[giorno]
        posizione, distacco = gp["piloti"].get(pilota, [None, None])
        if not gp["piloti"]:
            stato = "sprint" if gp["sprint"] else "senza fp3"
        else:
            stato = "senza tempo" if posizione is None else "fp3"
        righe.append((posizione, distacco, stato))
    pole[["posizione", "distacco", "stato"]] = pd.DataFrame(righe, columns=["posizione", "distacco", "stato"])
    return pole.astype({"posizione": "Int64", "distacco": float})


def istogramma_pole(pole):
    """Posizione in FP3 del poleman, probabilità cumulata P(tra i primi k) e distacco dal migliore della FP3."""
    dati = pole[pole["stato"].isin(["fp3", "senza tempo"])]
    con_tempo = dati[dati["stato"] == "fp3"]
    n = len(dati)
    ultima = max(10, int(con_tempo["posizione"].max()))
    posizioni = list(range(1, ultima + 1))
    etichette = [f"{k}°" for k in posizioni]
    if len(con_tempo) < n:
        etichette.append("senza tempo")
    sprint, assenti = (int((pole["stato"] == stato).sum()) for stato in ("sprint", "senza fp3"))
    esclusi = f"esclusi {sprint} weekend sprint" + (f" e {assenti} senza FP3" if assenti else "")
    fig = make_subplots(rows=3, cols=1, row_heights=[0.4, 0.28, 0.32], vertical_spacing=0.11, subplot_titles=[
        "Posizione in FP3 di chi ha fatto la pole", "Quanto spesso il poleman era tra i primi k della FP3",
        "Distacco del poleman dal migliore della FP3"])

    def barre(gruppi, x, larghezza, nomi, row, titolo):
        """Barre impilate per stagione; gruppi: valore da 0 a len(x) - 1 per ogni riga di dati."""
        for anno in sorted(dati["anno"].unique()):
            conteggi, dettagli = [], []
            for i, nome in enumerate(nomi):
                casi = dati[(gruppi == i) & (dati["anno"] == anno)]
                conteggi.append(len(casi))
                righe = [f"{c.pilota} · {c.gp}" + ("" if pd.isna(c.distacco) else f" · +{c.distacco:.3f} s".replace(".", ","))
                         for c in casi.itertuples()]
                dettagli.append([nome, 100 * int((gruppi == i).sum()) / n, "<br>".join(righe)])
            fig.add_bar(
                x=x, y=conteggi, width=larghezza, name=str(anno), legendgroup=str(anno), showlegend=row == 1,
                marker_color=COLORI_ANNO[anno], customdata=dettagli,
                hovertemplate=f"<b>{titolo} %{{customdata[0]}} · {anno}</b><br>%{{y}} pole "
                              "(%{customdata[1]:.0f}% con tutte le stagioni)<br>%{customdata[2]}<extra></extra>",
                row=row, col=1)

    indice = (dati["posizione"] - 1).fillna(ultima).astype(int)
    assi = list(range(1, len(etichette) + 1))
    barre(indice, assi, 0.75, etichette, 1, "FP3:")
    for i, totale in indice.value_counts().items():
        fig.add_annotation(x=i + 1, y=totale, text=f"{totale} · {100 * totale / n:.0f}%", showarrow=False, yshift=11, row=1, col=1)

    cumulata = [int((con_tempo["posizione"] <= k).sum()) for k in posizioni]
    fig.add_scatter(
        x=posizioni, y=[100 * c / n for c in cumulata], mode="lines+markers+text", showlegend=False,
        text=[f"{100 * c / n:.0f}%" for c in cumulata], textposition="top center", cliponaxis=False,
        line=dict(color="#191919", width=2, shape="hv"), marker=dict(color="#191919", size=7), customdata=cumulata,
        hovertemplate=f"<b>Tra i primi %{{x}}</b><br>%{{customdata}} pole su {n} (%{{y:.0f}}%)<extra></extra>", row=2, col=1)

    # round: 0,3 / 0,1 vale 2,999... e finirebbe nella barra precedente.
    classe = np.floor((dati["distacco"] / PASSO_DISTACCO).round(6)).fillna(-1).astype(int)
    classi = range(classe.max() + 1)
    nomi = [f"{i * PASSO_DISTACCO:.1f}–{(i + 1) * PASSO_DISTACCO:.1f} s".replace(".", ",") for i in classi]
    barre(classe, [(i + 0.5) * PASSO_DISTACCO for i in classi], 0.9 * PASSO_DISTACCO, nomi, 3, "Distacco")
    mediana = con_tempo["distacco"].median()
    fig.add_vline(x=mediana, line=dict(color="#666666", width=1, dash="dot"), row=3, col=1,
                  annotation_text=f"mediana {mediana:.3f} s".replace(".", ","))

    fig.update_layout(
        template="plotly_white", separators=",.", barmode="stack", height=1150, hovermode="closest",
        font=dict(color="#191919", size=14), margin=dict(l=70, r=30, t=130, b=60),
        title=dict(text="Chi fa la pole, dov'era in FP3?<br>"
                        f"<sup>{n} GP con FP3 · {esclusi} · pole = miglior tempo in Q3</sup>"),
        legend=dict(orientation="h", x=1, xanchor="right", y=1.03, yanchor="bottom", traceorder="normal"),
        hoverlabel=dict(bgcolor="white", font_color="#191919", align="left"),
    )
    fig.update_xaxes(showgrid=False, zeroline=False)
    fig.update_yaxes(gridcolor="#e7e7e7", zerolinecolor="#b0b0b0", rangemode="tozero")
    # Stesso asse nei primi due grafici: le posizioni restano incolonnate.
    campo = [0.4, len(etichette) + 0.6]
    fig.update_xaxes(range=campo, tickvals=assi, ticktext=etichette, title="Posizione in FP3", row=1, col=1)
    fig.update_xaxes(range=campo, tickvals=posizioni, title="Primi k della FP3", row=2, col=1)
    fig.update_xaxes(range=[0, (classe.max() + 1) * PASSO_DISTACCO], title="Secondi", row=3, col=1)
    fig.update_yaxes(title="Numero di pole", range=[0, 1.15 * indice.value_counts().max()], row=1, col=1)
    fig.update_yaxes(title="Pole (%)", range=[0, 112], tickvals=[0, 25, 50, 75, 100], row=2, col=1)
    fig.update_yaxes(title="Numero di pole", row=3, col=1)
    return fig


def mostra(fig, nome, prima=""):
    """Scrive la pagina, con l'HTML `prima` sopra la figura, e la apre nel browser (in WSL quello di Windows)."""
    pagina = Path(tempfile.gettempdir()) / f"{nome}.html"
    html = fig.to_html().replace("<html>", '<html lang="it">', 1)
    pagina.write_text(html.replace("<body>", f"<body>{prima}", 1), encoding="utf-8")
    if not shutil.which("explorer.exe"):
        webbrowser.open(pagina.as_uri())
        return
    windows = subprocess.run(["wslpath", "-w", pagina], capture_output=True, text=True, check=True).stdout.strip()
    # explorer.exe restituisce 1 anche quando apre la pagina.
    subprocess.run(["explorer.exe", windows], check=False)


if __name__ == "__main__":
    podi, partenze, guadagni = load()
    print(guadagni.to_string())
    print("\nProbabilità per posizione di arrivo")
    print(probabilita(guadagni).map("{:.1%}".format).T.to_string())
    mostra(boxplot_guadagni(podi, partenze, guadagni), "guadagni_boxplot")
    mostra(istogramma_guadagni(podi, guadagni), "guadagni_istogramma", pannello_punti(guadagni))
    pole = load_pole()
    print("\nPosizione in FP3 di chi ha fatto la pole")
    print(pole.to_string(index=False))
    mostra(istogramma_pole(pole), "istogramma_pole")
