// «Previsto e reale»: due grafici sullo stesso pilota, scelto dal menu.
// I dati di tutti i piloti sono già nella pagina e riguardano solo gare chiuse.
(function () {
  "use strict";
  // true: assi e curve partono da (0,0) e le barre si leggono sull'asse y, senza numeri.
  // false: grafico precedente, con gli assi da 0,6, le curve dal primo punto e i numeri sulle barre.
  const ORIGIN = true;
  const data = document.getElementById("position-data");
  if (!data) return;
  const pilots = JSON.parse(data.textContent);
  const root = document.getElementById("previsto-reale");
  const select = root.querySelector("#position-driver");
  const plots = root.querySelector(".position-plots");
  const table = root.querySelector(".position-values");
  const text = plots.dataset;
  const lang = document.documentElement.lang;
  const number = new Intl.NumberFormat(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const TICKS = ["1", "2", "3", "4+"];
  const START = ORIGIN ? 0 : 0.6;
  const SPAN = ORIGIN ? 4.4 : 3.8; // entrambi gli assi arrivano a 4,4
  const MARGIN = { left: 46, right: 24, top: 24, bottom: 46 };
  const MAX_RADIUS = 17;
  const NEAR = 5; // sotto questa distanza in pixel due punti si leggono insieme
  const REACH = 28;

  function svg(tag, attributes, parent) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    if (parent) parent.appendChild(element);
    return element;
  }

  // Cubica monotona (Fritsch-Carlson): passa per i punti senza creare massimi o minimi nuovi.
  function smooth(points) {
    const n = points.length;
    if (n < 2) return "";
    const slope = [];
    for (let i = 0; i < n - 1; i += 1) {
      slope.push((points[i + 1].y - points[i].y) / (points[i + 1].x - points[i].x));
    }
    const tangent = points.map((_, i) => {
      if (i === 0) return slope[0];
      if (i === n - 1) return slope[n - 2];
      return slope[i - 1] * slope[i] <= 0 ? 0 : (slope[i - 1] + slope[i]) / 2;
    });
    slope.forEach((s, i) => {
      if (!s) { tangent[i] = tangent[i + 1] = 0; return; }
      const size = Math.hypot(tangent[i] / s, tangent[i + 1] / s);
      if (size > 3) {
        tangent[i] *= 3 / size;
        tangent[i + 1] *= 3 / size;
      }
    });
    let path = `M${points[0].x} ${points[0].y}`;
    for (let i = 0; i < n - 1; i += 1) {
      const [a, b] = [points[i], points[i + 1]];
      const third = (b.x - a.x) / 3;
      path += `C${a.x + third} ${a.y + third * tangent[i]} ${b.x - third} ${b.y - third * tangent[i + 1]} ${b.x} ${b.y}`;
    }
    return path;
  }

  const place = (i) => (i === 3 ? text.out : `P${i + 1}`);
  const exact = (p) => `${p.hits} ${text.of} ${p.votes} (${Math.round((100 * p.hits) / p.votes)}%)`;

  function details(series, p) {
    return [
      [text[series.dataset.value], number.format(p.y)],
      [text.distance, number.format(p.distance)],
      [text.races, String(p.races)],
      [text.exact, exact(p)],
    ];
  }

  function draw(figure, pilot, largest) {
    const canvas = figure.querySelector(".position-canvas");
    const width = Math.max(240, canvas.clientWidth);
    const height = Math.min(width, 420);
    const x = (value) => MARGIN.left + ((value - START) / SPAN) * (width - MARGIN.left - MARGIN.right);
    const y = (value) => height - MARGIN.bottom - ((value - START) / SPAN) * (height - MARGIN.top - MARGIN.bottom);
    const plot = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "group" });
    plot.setAttribute("aria-label", `${figure.querySelector("figcaption").textContent} ${pilot.surname}`);
    (ORIGIN ? ["0", ...TICKS] : TICKS).forEach((label, i) => {
      const value = ORIGIN ? i : i + 1;
      svg("line", { class: "grid", x1: x(START), x2: x(4.4), y1: y(value), y2: y(value) }, plot);
      svg("line", { class: "grid", x1: x(value), x2: x(value), y1: y(START), y2: y(4.4) }, plot);
      svg("text", { x: x(value), y: height - MARGIN.bottom + 18, "text-anchor": "middle" }, plot).textContent = label;
      svg("text", { x: MARGIN.left - 10, y: y(value) + 4, "text-anchor": "end" }, plot).textContent = label;
    });
    svg("text", { x: x(START + SPAN / 2), y: height - 6, "text-anchor": "middle" }, plot).textContent = canvas.dataset.x;
    svg("text", { transform: `translate(12 ${y(START + SPAN / 2)}) rotate(-90)`, "text-anchor": "middle" }, plot).textContent = canvas.dataset.y;
    // Barre della distanza media, dietro tutto. Partono dalla base del riquadro e una
    // posizione è alta quanto sull'asse y: con ORIGIN l'asse ne dà il valore, altrimenti è scritto in cima.
    const height0 = y(START);
    const unit = y(1) - y(2);
    const bars = svg("g", {}, plot);
    svg("line", { class: "diagonal", x1: x(START), y1: y(START), x2: x(4.4), y2: y(4.4) }, plot);

    const all = [];
    const barWidth = Math.min(24, (x(2) - x(1)) * 0.32);
    [...figure.querySelectorAll("[data-series]")].forEach((series, side) => {
      const points = pilot[figure.dataset.chart][series.dataset.series]
        .map((p, i) => p && { ...p, i, series, x: x(i + 1), y: y(p.y), value: p })
        .filter(Boolean);
      // L'origine è solo disegno: non entra tra i punti e manca se la serie è vuota.
      const path = ORIGIN && points.length ? [{ x: x(0), y: y(0) }, ...points] : points;
      svg("path", { class: `curve ${series.className}`, d: smooth(path) }, plot);
      for (const point of points) {
        const size = point.distance * unit;
        point.bar = svg("rect", {
          class: `distance ${series.className}`, width: barWidth, height: size,
          x: point.x + (side ? 1 : -1 - barWidth), y: height0 - size,
        }, bars);
      }
      all.push(...points);
    });
    if (!all.length) {
      const note = document.createElement("p");
      note.className = "stats-note";
      note.textContent = text.none;
      canvas.replaceChildren(note);
      return;
    }
    let active = null;
    const close = () => {
      if (active) for (const item of [active.node, active.bar]) item.classList.remove("active");
      active = null;
      plotTip.close(plot);
    };
    // target: il cerchio o la barra indicata, a cui si aggancia la finestra.
    let shown = null;
    const show = (point, target = point.node) => {
      close();
      active = point;
      shown = target;
      for (const item of [point.node, point.bar]) item.classList.add("active");
      const where = `${figure.dataset.prefix}: ${place(point.i)}`;
      const same = target === point.bar ? [point] : all.filter((p) => p.i === point.i && Math.abs(p.y - point.y) < NEAR);
      plotTip.open({
        owner: plot,
        color: getComputedStyle(point.series).getPropertyValue("--series").trim(),
        title: same.length > 1 ? where : `${point.series.textContent} · ${where}`,
        rows: same.flatMap((p) => details(p.series, p.value).map(([label, value], line) => [
          same.length > 1 && !line ? `${p.series.textContent} · ${label}` : label, value,
        ])),
        anchor() {
          const { left, right, top, bottom } = target.getBoundingClientRect();
          return { left, right, top, bottom, y: (top + bottom) / 2 };
        },
      });
    };
    for (const point of all) {
      const label = details(point.series, point.value).map((row) => row.join(": ")).join(", ");
      point.node = svg("circle", {
        class: `marker ${point.series.className}`, cx: point.x, cy: point.y,
        // Area, non raggio, proporzionale alle gare: stessa scala nei due grafici.
        r: MAX_RADIUS * Math.sqrt(point.races / largest),
        tabindex: 0, role: "img",
        "aria-label": `${point.series.textContent}, ${figure.dataset.prefix}: ${place(point.i)}. ${label}`,
      }, plot);
      point.node.addEventListener("focus", () => { show(point); plotTip.settle(); });
      point.node.addEventListener("blur", close);
    }
    // Senza ORIGIN il valore va sopra la barra; se lì c'è un cerchio, appena dentro la barra.
    const values = ORIGIN ? null : svg("g", { "aria-hidden": "true" }, plot);
    for (const { bar, distance } of ORIGIN ? [] : all) {
      const middle = Number(bar.getAttribute("x")) + barWidth / 2;
      const top = Number(bar.getAttribute("y"));
      const free = (line) => all.every((p) => (
        Math.hypot(p.x - middle, p.y - (line - 4)) > Number(p.node.getAttribute("r")) + 8));
      const [above, inside] = [top - 4, top + 13];
      const line = !free(above) && height0 - top > 16 && free(inside) ? inside : above;
      svg("text", { class: "distance-value", x: middle, y: line, "text-anchor": "middle" }, values)
        .textContent = number.format(distance);
    }
    const track = (event) => {
      const box = plot.getBoundingClientRect();
      const distance = (p) => Math.hypot(box.left + p.x - event.clientX, box.top + p.y - event.clientY);
      const nearest = all.reduce((best, p) => (distance(p) < distance(best) ? p : best));
      const inBar = all.find((p) => {
        const { left, right, top, bottom } = p.bar.getBoundingClientRect();
        return event.clientX >= left && event.clientX <= right && event.clientY >= top && event.clientY <= bottom;
      });
      // Sopra un cerchio vince il cerchio; altrimenti la barra; poi il cerchio più vicino.
      const onMarker = distance(nearest) <= Math.max(10, Number(nearest.node.getAttribute("r")));
      const [point, target] = !onMarker && inBar ? [inBar, inBar.bar] : [nearest, nearest.node];
      if (target === nearest.node && distance(nearest) > REACH) close();
      else if (point !== active || target !== shown || event.type === "click") show(point, target);
    };
    plot.addEventListener("pointermove", (event) => { if (event.pointerType !== "touch") track(event); });
    plot.addEventListener("click", track);
    plot.addEventListener("pointerleave", (event) => { if (event.pointerType !== "touch") close(); });
    canvas.replaceChildren(plot);
  }

  function fillTable(pilot) {
    const blocks = [...plots.querySelectorAll("figure")].map((figure) => {
      const element = document.createElement("table");
      element.createCaption().textContent = figure.querySelector("figcaption").textContent;
      const head = element.createTHead().insertRow();
      const series = [...figure.querySelectorAll("[data-series]")];
      const titles = [text.position, ...series.flatMap((item) => (
        [text[item.dataset.value], text.distance, text.races, text.exact].map((label) => `${item.textContent} · ${label}`)))];
      for (const title of titles) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = title;
        head.appendChild(cell);
      }
      const body = element.createTBody();
      TICKS.forEach((_, i) => {
        const row = body.insertRow();
        const name = document.createElement("th");
        name.scope = "row";
        name.textContent = place(i);
        row.appendChild(name);
        for (const item of series) {
          const p = pilot[figure.dataset.chart][item.dataset.series][i];
          for (const value of p ? details(item, p).map((pair) => pair[1]) : ["—", "—", "0", "—"]) {
            row.insertCell().textContent = value;
          }
        }
      });
      return element;
    });
    table.querySelector("div").replaceChildren(...blocks);
  }

  function render() {
    const pilot = pilots.find((item) => item.code === select.value) || pilots[0];
    plotTip.close();
    const largest = Math.max(1, ...["truth", "guess"].flatMap((chart) => (
      Object.values(pilot[chart]).flat().map((p) => (p ? p.races : 0)))));
    for (const figure of plots.querySelectorAll("figure")) draw(figure, pilot, largest);
    fillTable(pilot);
  }

  for (const element of [root.querySelector(".position-pick"), plots, table]) element.hidden = false;
  root.querySelector(".position-origin").hidden = !ORIGIN;
  select.addEventListener("change", render);
  let drawn = 0;
  new ResizeObserver(() => {
    const width = plots.clientWidth;
    if (width && width !== drawn) {
      drawn = width;
      render();
    }
  }).observe(plots);
})();
