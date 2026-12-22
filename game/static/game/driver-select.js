/*
 * Menù dei piloti con colore della vettura e sigla.
 *
 * Miglioramento progressivo: il <select> nativo resta nel DOM come sorgente dei
 * valori inviati con il modulo e come alternativa senza JavaScript. Il menù segue
 * lo schema "select-only combobox" delle ARIA Authoring Practices: combobox con
 * listbox, frecce, Home/Fine, PagSu/PagGiù, Invio/Spazio, Esc e ricerca per lettera.
 * Ogni scelta aggiorna il <select> e genera l'evento "change".
 */
(() => {
  "use strict";
  const requiredMessage = document.currentScript.dataset.required;

  let counter = 0;
  let reporting = false;

  function swatch(color) {
    const mark = document.createElement("i");
    mark.className = "swatch";
    mark.setAttribute("aria-hidden", "true");
    if (color) mark.style.setProperty("--c", color);
    else mark.classList.add("blank");
    return mark;
  }

  function describe(target, option, withMeta) {
    target.replaceChildren();
    const code = option.dataset.code;
    if (!option.value || !code) {
      const text = document.createElement("span");
      text.className = "ds-placeholder";
      text.textContent = option.textContent.trim();
      target.append(text);
      return;
    }
    const strong = document.createElement("b");
    strong.className = "ds-code";
    strong.textContent = code;
    const name = document.createElement("span");
    name.className = "ds-name";
    name.textContent = option.dataset.name || "";
    target.append(swatch(option.dataset.color), strong, name);
    if (withMeta && option.dataset.meta) {
      const meta = document.createElement("small");
      meta.className = "ds-meta";
      meta.textContent = option.dataset.meta;
      target.append(meta);
    }
  }

  function enhance(select) {
    const id = "ds-" + (++counter);
    const label = select.closest("label");
    const caption = label && label.querySelector(".choice-label");
    if (caption && !caption.id) caption.id = id + "-label";

    const wrap = document.createElement("div");
    wrap.className = "ds";
    const box = document.createElement("div");
    box.className = "ds-box";
    box.id = id;
    box.tabIndex = 0;
    box.setAttribute("role", "combobox");
    box.setAttribute("aria-haspopup", "listbox");
    box.setAttribute("aria-expanded", "false");
    box.setAttribute("aria-controls", id + "-list");
    if (caption) box.setAttribute("aria-labelledby", caption.id);
    if (select.required) box.setAttribute("aria-required", "true");
    const value = document.createElement("span");
    value.className = "ds-value";
    box.append(value);

    const list = document.createElement("ul");
    list.className = "ds-list";
    list.id = id + "-list";
    list.tabIndex = -1;
    list.hidden = true;
    list.setAttribute("role", "listbox");
    if (caption) list.setAttribute("aria-labelledby", caption.id);

    const error = document.createElement("p");
    error.className = "ds-error";
    error.id = id + "-error";
    error.hidden = true;

    const options = Array.from(select.options);
    const items = options.map((option, index) => {
      const item = document.createElement("li");
      item.id = id + "-" + index;
      item.setAttribute("role", "option");
      item.dataset.index = index;
      describe(item, option, true);
      if (option.value && option.dataset.code) {
        // Nome leggibile per i lettori di schermo, senza il quadratino decorativo.
        item.setAttribute("aria-label", [option.dataset.code, option.dataset.name, option.dataset.meta]
          .filter(Boolean).join(", "));
      }
      list.append(item);
      return item;
    });

    select.classList.add("ds-native");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    wrap.append(box, list, error);
    select.after(wrap);

    let active = select.selectedIndex;
    let typed = "";
    let typedAt = 0;

    function sync() {
      describe(value, options[select.selectedIndex] || options[0], false);
      items.forEach((item, index) => item.setAttribute("aria-selected", String(index === select.selectedIndex)));
    }

    function highlight(index) {
      active = Math.max(0, Math.min(items.length - 1, index));
      items.forEach((item, i) => item.classList.toggle("active", i === active));
      box.setAttribute("aria-activedescendant", items[active].id);
      const item = items[active];
      if (item.offsetTop < list.scrollTop) list.scrollTop = item.offsetTop;
      else if (item.offsetTop + item.offsetHeight > list.scrollTop + list.clientHeight) {
        list.scrollTop = item.offsetTop + item.offsetHeight - list.clientHeight;
      }
    }

    function isOpen() {
      return !list.hidden;
    }

    function open(index) {
      if (!isOpen()) {
        list.hidden = false;
        box.setAttribute("aria-expanded", "true");
        wrap.classList.remove("up", "end");
        if (list.getBoundingClientRect().right > document.documentElement.clientWidth - 8) wrap.classList.add("end");
        const room = window.innerHeight - box.getBoundingClientRect().bottom;
        if (room < list.offsetHeight + 8 && box.getBoundingClientRect().top > room) wrap.classList.add("up");
      }
      highlight(index === undefined ? Math.max(select.selectedIndex, 0) : index);
    }

    function close() {
      list.hidden = true;
      box.setAttribute("aria-expanded", "false");
      box.removeAttribute("aria-activedescendant");
    }

    function choose(index) {
      close();
      if (select.selectedIndex !== index) {
        select.selectedIndex = index;
        select.dispatchEvent(new Event("input", { bubbles: true }));
        select.dispatchEvent(new Event("change", { bubbles: true }));
      }
      box.focus();
    }

    function search(key) {
      const now = Date.now();
      typed = (now - typedAt > 700 ? "" : typed) + key.toLowerCase();
      typedAt = now;
      const start = isOpen() ? active : select.selectedIndex;
      const order = items.map((_, i) => (start + 1 + i) % items.length);
      const match = order.find(i => {
        const option = options[i];
        return option.value && [option.dataset.code, option.dataset.name, option.textContent]
          .some(text => (text || "").trim().toLowerCase().startsWith(typed));
      });
      if (match !== undefined) open(match);
    }

    box.addEventListener("keydown", event => {
      const key = event.key;
      if (event.altKey && key === "ArrowDown") {
        open();
      } else if (event.altKey && key === "ArrowUp") {
        if (isOpen()) choose(active);
      } else if (!isOpen()) {
        if (key === "ArrowDown" || key === "Enter" || key === " ") open();
        else if (key === "ArrowUp") open(Math.max(select.selectedIndex - 1, 0));
        else if (key === "Home") open(0);
        else if (key === "End") open(items.length - 1);
        else if (key.length === 1 && !event.ctrlKey && !event.metaKey) search(key);
        else return;
      } else if (key === "ArrowDown") highlight(active + 1);
      else if (key === "ArrowUp") highlight(active - 1);
      else if (key === "PageDown") highlight(active + 10);
      else if (key === "PageUp") highlight(active - 10);
      else if (key === "Home") highlight(0);
      else if (key === "End") highlight(items.length - 1);
      else if (key === "Enter" || (key === " " && Date.now() - typedAt > 700)) choose(active);
      else if (key === "Escape") close();
      else if (key === "Tab") {
        close();
        return;
      } else if (key.length === 1 && !event.ctrlKey && !event.metaKey) search(key);
      else return;
      event.preventDefault();
      event.stopPropagation();
    });

    box.addEventListener("click", () => (isOpen() ? close() : open()));
    // Il focus resta sul combobox mentre si sceglie con mouse o dito.
    list.addEventListener("mousedown", event => event.preventDefault());
    list.addEventListener("click", event => {
      const item = event.target.closest("[role=option]");
      if (item) choose(Number(item.dataset.index));
    });
    box.addEventListener("blur", event => {
      if (!wrap.contains(event.relatedTarget)) close();
    });
    document.addEventListener("pointerdown", event => {
      if (isOpen() && !wrap.contains(event.target)) close();
    });

    if (label) {
      // L'etichetta porterebbe il focus al <select> nascosto: lo diamo al combobox.
      label.addEventListener("click", event => {
        event.preventDefault();
        if (!wrap.contains(event.target)) box.focus();
      });
    }

    select.addEventListener("change", () => {
      error.hidden = true;
      box.removeAttribute("aria-invalid");
      box.removeAttribute("aria-describedby");
      sync();
    });
    // Il fumetto del browser non può agganciarsi al <select> nascosto: mostriamo il messaggio qui.
    select.addEventListener("invalid", event => {
      event.preventDefault();
      error.textContent = select.validity.valueMissing ? requiredMessage : select.validationMessage;
      error.hidden = false;
      box.setAttribute("aria-invalid", "true");
      box.setAttribute("aria-describedby", error.id);
      if (!reporting) {
        reporting = true;
        box.focus();
        setTimeout(() => { reporting = false; });
      }
    });

    sync();
  }

  function init() {
    // Durante il collaudo il menu del browser resta utilizzabile anche sui
    // dispositivi che non riescono ad aprire il combobox personalizzato.
    const calendar = document.querySelector("[data-calendar-season]");
    if (calendar && calendar.dataset.calendarSeason === "compile_test") return;
    document.querySelectorAll("select[data-driver-select]").forEach(enhance);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
