// Tabelle ordinabili: [data-sortable] contiene una tabella con intestazioni
// th[data-sort-type="number|text"] e celle con data-sort (valore grezzo).
// Senza JavaScript la tabella resta nell'ordine del server (per posizione).
// Primo clic: ordine indicato da data-sort-first (predefinito crescente);
// un clic sulla colonna già ordinata inverte. A parità vale l'ordine iniziale.
(function () {
  "use strict";
  const collator = new Intl.Collator(document.documentElement.lang, { sensitivity: "base", numeric: true });

  function value(row, index, type) {
    const cell = row.cells[index];
    const raw = cell.dataset.sort !== undefined ? cell.dataset.sort : cell.textContent.trim();
    if (type !== "number") return raw;
    const number = parseFloat(raw.replace(",", "."));
    return Number.isNaN(number) ? -Infinity : number;
  }

  function setup(container) {
    const table = container.querySelector("table");
    const body = table && table.tBodies[0];
    if (!body) return;
    const rows = Array.from(body.rows);
    rows.forEach((row, i) => { row.dataset.order = i; });
    const headers = Array.from(table.tHead.rows[0].cells);

    headers.forEach((th, index) => {
      const type = th.dataset.sortType;
      if (!type) return;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "sort-button";
      while (th.firstChild) button.appendChild(th.firstChild);
      const icon = document.createElement("span");
      icon.className = "sort-icon";
      icon.setAttribute("aria-hidden", "true");
      button.appendChild(icon);
      th.appendChild(button);

      button.addEventListener("click", () => {
        const current = th.getAttribute("aria-sort");
        const direction = current === "ascending" ? "descending"
          : current === "descending" ? "ascending"
          : th.dataset.sortFirst || "ascending";
        const sign = direction === "ascending" ? 1 : -1;
        const sorted = Array.from(body.rows).sort((a, b) => {
          const dnfDifference = Number(a.hasAttribute("data-dnf")) - Number(b.hasAttribute("data-dnf"));
          if (dnfDifference) return dnfDifference;
          const x = value(a, index, type);
          const y = value(b, index, type);
          const diff = type === "number" ? x - y : collator.compare(x, y);
          return sign * diff || a.dataset.order - b.dataset.order;
        });
        sorted.forEach((row) => body.appendChild(row));
        headers.forEach((other) => other.removeAttribute("aria-sort"));
        th.setAttribute("aria-sort", direction);
      });
    });
    for (const hint of container.querySelectorAll("[data-sort-hint]")) hint.hidden = false;
  }

  document.querySelectorAll("[data-sortable]").forEach(setup);
})();
