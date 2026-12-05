// Router and top strip. Each view module exports render(container) and may return a cleanup.
import * as api from "./api.js";
import * as live from "./views/live.js";
import * as tester from "./views/tester.js";
import * as policy from "./views/policy.js";
import * as metricsView from "./views/metrics.js";
import { maybeStartTour, startTour } from "./tour.js";

const views = { live, tester, policy, metrics: metricsView };
let cleanup = null;

export function toast(message) {
  const box = document.getElementById("toast");
  box.textContent = message;
  box.classList.add("show");
  clearTimeout(box.timer);
  box.timer = setTimeout(() => box.classList.remove("show"), 3500);
}

export async function refreshStatus() {
  try {
    const [status, report] = await Promise.all([api.health(), api.metrics()]);
    document.getElementById("policy-sha").textContent = status.policy_sha.slice(0, 12);
    document.getElementById("model-sha").textContent =
      status.model_degraded ? "vocabulary only" : status.model_sha.slice(0, 12);
    const ledger = report.report && report.report.sections && report.report.sections.ledger;
    document.getElementById("ledger-status").textContent = ledger
      ? `${ledger.entries} entries, ${ledger.verified ? "verified" : "check failed"}`
      : "no run yet";
  } catch (error) {
    document.getElementById("policy-sha").textContent = "offline";
  }
}

function show() {
  // "#tester?check" opens a view and runs its main action, for demos and screenshots.
  const [name] = (location.hash || "#tester").slice(1).split("?");
  const view = views[name] || tester;
  if (cleanup) cleanup();
  document.querySelectorAll(".rail a").forEach((link) => {
    link.toggleAttribute("aria-current", link.dataset.view === name);
    if (link.dataset.view === name) link.setAttribute("aria-current", "page");
  });
  const main = document.getElementById("view");
  const page = document.createElement("div");
  page.className = "view";
  main.replaceChildren(page);
  cleanup = view.render(page) || null;
  main.focus({ preventScroll: true });
  window.scrollTo({ top: 0 });
}

window.addEventListener("hashchange", show);
document.getElementById("tour-start").addEventListener("click", startTour);
refreshStatus();
show();
maybeStartTour();
