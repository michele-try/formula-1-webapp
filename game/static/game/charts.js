// Finestra dei valori, unica per tutti i grafici. È un aiuto visivo: gli stessi
// dati restano nell'aria-label dei piloti e nella tabella «Valori per round».
const plotTip = (function () {
  "use strict";
  const MARGIN = 8; // distanza minima dai bordi della finestra del browser
  const GAP = 10; // spazio per la freccina
  const tip = document.createElement("div");
  const dot = document.createElement("div");
  tip.className = "plot-tip";
  dot.className = "plot-dot";
  for (const element of [tip, dot]) {
    element.setAttribute("aria-hidden", "true");
    element.hidden = true;
    document.body.appendChild(element);
  }
  let current = null; // { owner, anchor, title, rows, color, dot }
  let placed = null;
  let settling = false;

  function close(owner) {
    if (!current || (owner && current.owner !== owner)) return;
    current = null;
    tip.hidden = dot.hidden = true;
  }

  const clamp = (value, min, max) => Math.max(min, Math.min(value, max));

  // L'ancora è un riquadro {left, right, top, bottom} con la quota y del dato.
  function place() {
    const a = current.anchor();
    const { width, height } = tip.getBoundingClientRect();
    const maxX = document.documentElement.clientWidth - MARGIN - width;
    const maxY = document.documentElement.clientHeight - MARGIN - height;
    let side = "bottom";
    if (a.right + GAP <= maxX) side = "right";
    else if (a.left - GAP - width >= MARGIN) side = "left";
    else if (a.top - GAP - height >= MARGIN) side = "top";
    const middle = (a.left + a.right) / 2;
    const wanted = {
      right: [a.right + GAP, a.y - height / 2],
      left: [a.left - GAP - width, a.y - height / 2],
      top: [middle - width / 2, a.top - GAP - height],
      bottom: [middle - width / 2, a.bottom + GAP],
    }[side];
    const x = clamp(wanted[0], MARGIN, Math.max(MARGIN, maxX));
    const y = clamp(wanted[1], MARGIN, Math.max(MARGIN, maxY));
    const horizontal = side === "right" || side === "left";
    // La posizione della freccina parte dal bordo interno, spesso 2 px.
    const arrow = horizontal ? clamp(a.y - y, 12, height - 12) : clamp(middle - x, 12, width - 12);
    tip.dataset.side = side;
    tip.style.setProperty("--arrow", `${arrow - 2}px`);
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
    dot.style.left = `${middle}px`;
    dot.style.top = `${a.y}px`;
    placed = a;
  }

  // textContent: i nomi dei giocatori sono testo libero.
  function open(options) {
    current = options;
    const title = document.createElement("div");
    title.className = "plot-tip-title";
    title.textContent = options.title;
    const rows = options.rows.map((cells) => {
      const row = document.createElement("div");
      row.className = "plot-tip-row";
      for (const text of cells) {
        const span = document.createElement("span");
        span.textContent = text;
        row.appendChild(span);
      }
      return row;
    });
    tip.replaceChildren(title, ...rows);
    for (const element of [tip, dot]) element.style.setProperty("--tip", options.color);
    tip.hidden = false;
    dot.hidden = !options.dot;
    place();
  }

  // Il focus da tastiera può far scorrere il contenitore: fino al fotogramma
  // successivo la finestra segue il dato invece di chiudersi.
  function settle() {
    settling = true;
    requestAnimationFrame(() => { settling = false; });
  }

  document.addEventListener("scroll", () => {
    if (!current) return;
    if (settling) return place();
    const now = current.anchor();
    // Ignora gli scorrimenti che non spostano il dato.
    if (Math.abs(now.left - placed.left) > 1 || Math.abs(now.y - placed.y) > 1) close();
  }, { capture: true, passive: true });
  window.addEventListener("resize", () => close());
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
  document.addEventListener("pointerdown", (event) => {
    if (current && !current.owner.contains(event.target)) close();
  });
  document.addEventListener("change", (event) => {
    if (event.target.closest(".mode-switch")) close();
  });

  return { open, close, settle };
})();

// Legenda interattiva dei grafici della dashboard.
// Ogni voce .key-item[data-series] di .plot-key[data-legend=X] diventa un
// pulsante con aria-pressed (premuto = linea visibile) che nasconde o mostra
// gli elementi [data-series] dello svg[data-plot=X]. «Mostra tutti» ripristina.
// Senza JavaScript la legenda resta testuale e il grafico completo.
(function () {
  "use strict";

  function setup(legend) {
    const plot = document.querySelector(`svg[data-plot="${legend.dataset.legend}"]`);
    if (!plot) return;
    const buttons = [];
    legend.setAttribute("role", "group");
    if (legend.dataset.legendLabel) legend.setAttribute("aria-label", legend.dataset.legendLabel);

    const showAll = document.createElement("button");
    showAll.type = "button";
    showAll.className = "key-all";
    showAll.textContent = legend.dataset.showAll;

    function apply(button) {
      const visible = button.getAttribute("aria-pressed") === "true";
      plotTip.close();
      for (const item of plot.querySelectorAll(`[data-series="${button.dataset.series}"]`)) {
        item.style.display = visible ? "" : "none";
      }
    }

    function refresh() {
      showAll.disabled = buttons.every((b) => b.getAttribute("aria-pressed") === "true");
    }

    for (const item of legend.querySelectorAll(".key-item[data-series]")) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = item.className;
      button.dataset.series = item.dataset.series;
      button.setAttribute("style", item.getAttribute("style") || "");
      button.setAttribute("aria-pressed", "true");
      while (item.firstChild) button.appendChild(item.firstChild);
      item.replaceWith(button);
      buttons.push(button);
      button.addEventListener("click", () => {
        const pressed = button.getAttribute("aria-pressed") === "true";
        button.setAttribute("aria-pressed", String(!pressed));
        apply(button);
        refresh();
      });
    }
    if (buttons.length < 2) return;

    showAll.addEventListener("click", () => {
      for (const button of buttons) {
        button.setAttribute("aria-pressed", "true");
        apply(button);
      }
      refresh();
      buttons[0].focus();
    });
    legend.appendChild(showAll);
    refresh();
  }

  document.querySelectorAll(".plot-key[data-legend]").forEach(setup);
})();

// Istogramma del potenziale: stessa finestra con mouse, tastiera e touch.
(function () {
  "use strict";
  for (const button of document.querySelectorAll("[data-potential-panel] .potential-driver")) {
    const labels = button.closest(".potential-chart").dataset;
    const bar = button.querySelector(".potential-bar");
    const value = button.querySelector(".potential-value");
    const show = () => plotTip.open({
      owner: button,
      color: bar.getAttribute("fill"),
      title: button.dataset.name,
      rows: [
        [labels.labelPotential, button.dataset.potential],
        [labels.labelMean, button.dataset.mean],
        [labels.labelPersonal, button.dataset.personal],
      ],
      anchor() {
        const { left, right, top } = bar.getBoundingClientRect();
        return { left, right, top: value.getBoundingClientRect().top, bottom: top, y: top };
      },
    });
    button.removeAttribute("title");
    // Al tocco pensa il click: così uno scorrimento non apre la finestra.
    button.addEventListener("pointerenter", (event) => { if (event.pointerType !== "touch") show(); });
    button.addEventListener("pointerleave", (event) => {
      if (event.pointerType !== "touch") plotTip.close(button);
    });
    button.addEventListener("focus", () => { show(); plotTip.settle(); });
    button.addEventListener("blur", () => plotTip.close(button));
    button.addEventListener("click", show);
  }
})();

// Punti cumulati: la finestra segue il punto visibile più vicino al puntatore.
(function () {
  "use strict";
  const REACH = 40; // pixel
  const plot = document.querySelector('svg[data-plot="cumulati"]');
  if (!plot) return;
  const scroller = plot.closest(".plot-scroll");
  const rounds = [...plot.parentElement.querySelectorAll(".plot-axis span")].map(
    (span) => (span.title ? `${span.textContent} · ${span.title}` : span.textContent),
  );
  const lines = [...plot.querySelectorAll("polyline[data-values]")].map((line) => ({
    group: line.closest("[data-series]"),
    name: line.dataset.name,
    values: line.dataset.values.split(","),
    points: [...line.points].map(({ x, y }) => ({ x, y })),
    color: line.getAttribute("stroke"),
  }));

  // Lo svg è stirato (preserveAspectRatio="none"): x e y hanno scale diverse.
  function toScreen({ x, y }) {
    const box = plot.getBoundingClientRect();
    const view = plot.viewBox.baseVal;
    return { x: box.left + (x / view.width) * box.width, y: box.top + (y / view.height) * box.height };
  }

  function track(event) {
    const clip = scroller.getBoundingClientRect();
    const visible = lines.filter((line) => line.group.style.display !== "none");
    let best = null;
    let reach = REACH;
    for (const line of visible) {
      line.points.forEach((point, round) => {
        const { x, y } = toScreen(point);
        if (x < clip.left || x > clip.right) return;
        const distance = Math.hypot(x - event.clientX, y - event.clientY);
        // A parità vince l'ultima linea, quella disegnata sopra.
        if (distance <= reach) {
          reach = distance;
          best = { line, round, point };
        }
      });
    }
    if (!best) return plotTip.close(scroller);
    const { line, round, point } = best;
    const same = visible.filter((other) => other.values[round] === line.values[round]);
    const { labelRound, labelPoints } = plot.dataset;
    plotTip.open({
      owner: scroller,
      color: line.color,
      dot: true,
      // Punti coincidenti: il titolo è il round e ogni giocatore ha la sua riga.
      title: same.length > 1 ? rounds[round] : line.name,
      rows: same.length > 1
        ? same.map((other) => [other.name, other.values[round]])
        : [[labelRound, rounds[round]], [labelPoints, line.values[round]]],
      anchor() {
        const { x, y } = toScreen(point);
        return { left: x, right: x, top: y, bottom: y, y };
      },
    });
  }

  // «Via» e l'ultimo round cadono sul bordo dello svg: ascolta tutto il contenitore.
  scroller.addEventListener("pointermove", (event) => { if (event.pointerType !== "touch") track(event); });
  scroller.addEventListener("click", track);
  scroller.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "touch") plotTip.close(scroller);
  });
})();
