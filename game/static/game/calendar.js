// Ogni scheda del browser conserva la posizione del calendario per stagione.
(() => {
  const calendar = document.querySelector('[data-calendar-season]');
  if (!calendar) return;
  const key = `f1-calendar-${calendar.dataset.calendarSeason}`;

  function remember() {
    try { sessionStorage.setItem(key, String(calendar.scrollLeft)); }
    catch { /* Il calendario resta utilizzabile con storage disabilitato. */ }
  }

  let saved = null;
  try { saved = sessionStorage.getItem(key); } catch { /* storage disabilitato */ }
  if (saved !== null && Number.isFinite(Number(saved))) {
    calendar.scrollLeft = Number(saved);
  } else {
    const active = calendar.querySelector('[aria-current="page"]');
    if (active) {
      const bounds = calendar.getBoundingClientRect();
      const link = active.getBoundingClientRect();
      if (link.right > bounds.right || link.left < bounds.left) {
        calendar.scrollLeft += link.left - bounds.left;
      }
    }
  }

  calendar.addEventListener('scroll', remember, { passive: true });
  calendar.addEventListener('click', remember);
  window.addEventListener('pagehide', remember);
})();
