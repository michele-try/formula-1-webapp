// Versus nella precisione della dashboard.
// Senza JavaScript il menù si invia con il pulsante (GET ?versus=<pk>) e il
// server rende la stessa vista. Con JavaScript il cambio scarica la pagina con
// i nuovi parametri e sostituisce solo la sezione #precisione; l'indirizzo è
// aggiornato così ricaricare o condividere il link mostra lo stesso confronto.
(function () {
  "use strict";

  function enhance(root) {
    const form = root.querySelector("form[data-versus]");
    if (form) form.classList.add("versus-live");
  }

  function target(form) {
    const url = new URL(form.action, location.href);
    const params = new URLSearchParams(new FormData(form));
    if (!params.get("versus")) params.delete("versus");
    url.search = params.toString();
    url.hash = "";
    return url;
  }

  document.addEventListener("change", async (event) => {
    const select = event.target;
    const form = select.closest && select.closest("form[data-versus]");
    if (!form) return;
    const section = form.closest("#precisione");
    const url = target(form);
    section.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(url, { credentials: "same-origin", headers: { Accept: "text/html" } });
      if (!response.ok) throw new Error(response.status);
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const fresh = page.getElementById("precisione");
      if (!fresh) throw new Error("sezione mancante");
      section.replaceWith(fresh);
      enhance(fresh);
      history.replaceState(null, "", url.pathname + url.search + "#precisione");
      document.querySelector(".language-switch [name=next]").value = location.pathname + location.search + location.hash;
      const ruleVersus = document.querySelector("#scoring-rule-select").form.querySelector("[name=versus]");
      if (ruleVersus) ruleVersus.value = url.searchParams.get("versus") || "";
      const again = fresh.querySelector("#versus-select");
      if (again) again.focus();
    } catch (error) {
      form.submit();
    }
  });

  enhance(document);
})();
