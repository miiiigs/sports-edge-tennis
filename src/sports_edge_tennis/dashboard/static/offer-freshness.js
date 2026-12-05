// Review candidate: refresh current-offer documents, not provider feeds.
// Historical pages do not load this script. Old documents that never loaded
// this code cannot be recalled. No claim of hard real-time under browser sleep.
(function () {
  "use strict";
  const content = document.getElementById("main");
  const notice = document.getElementById("offer-freshness-notice");
  if (!content || !notice) return;
  const LEASE_MS = 30000;
  let initialized = false;
  let refreshing = false;
  let timer;
  function conceal() {
    content.hidden = true;
    content.setAttribute("inert", "");
    notice.hidden = false;
    if (timer !== undefined) window.clearTimeout(timer);
  }
  function reloadFresh() {
    conceal();
    if (refreshing || document.visibilityState !== "visible" || navigator.onLine === false) return;
    refreshing = true;
    // Navigation preserves the current URL/date/timezone. Hide the old content
    // BEFORE network navigation so failed or slow refresh does not expose it.
    window.location.reload();
  }
  function revealFresh() {
    if (document.visibilityState !== "visible" || navigator.onLine === false) {
      conceal();
      return;
    }
    // The server budget is bounded by both books and scheduled start.
    // Deduct the entire navigation duration, including server processing,
    // transport and parsing, rather than starting a new lease on receipt.
    const rawBudget = content.getAttribute("data-offer-budget-ms");
    const budget = rawBudget === null || rawBudget.trim() === "" ? 0 : Number(rawBudget);
    const remaining = Math.min(LEASE_MS, budget) - window.performance.now();
    if (!Number.isFinite(remaining) || remaining <= 0) {
      conceal();
      return;
    }
    content.hidden = false;
    content.removeAttribute("inert");
    notice.hidden = true;
    timer = window.setTimeout(reloadFresh, remaining);
  }
  window.addEventListener("pageshow", function (event) {
    if (event.persisted || initialized) {
      reloadFresh();
      return;
    }
    initialized = true;
    const navigation = window.performance && window.performance.getEntriesByType
      ? window.performance.getEntriesByType("navigation")[0] : null;
    if (!navigation || navigation.type === "back_forward" ||
        navigation.responseEnd <= 0 ||
        window.performance.now() - navigation.responseEnd > LEASE_MS) {
      reloadFresh();
      return;
    }
    revealFresh();
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible") conceal();
    else if (initialized) reloadFresh();
  });
  window.addEventListener("pagehide", conceal);
  window.addEventListener("offline", conceal);
  window.addEventListener("online", reloadFresh);
  window.addEventListener("focus", function () {
    if (initialized) reloadFresh();
  });
})();
