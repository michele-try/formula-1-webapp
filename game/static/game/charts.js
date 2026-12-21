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
