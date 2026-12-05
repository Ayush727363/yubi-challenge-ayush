// Guided tour: a spotlight on one part of the console and a card that explains it.
// It moves between views by itself. Esc or "Skip tour" ends it; arrow keys step through it.

const STEPS = [
  { view: "live", target: "rail", title: "Four views",
    text: "Live wall watches simulated calls as they happen, Transcript tester checks one call, " +
      "Policy lab changes the rules, Metrics shows how well the auditor does." },
  { view: "live", target: "status", title: "What every verdict is pinned to",
    text: "The policy and model versions in force, and whether the hash-chained audit ledger of the " +
      "last run verifies. Every verdict names the policy and model that produced it." },
  { view: "live", target: "live-controls", title: "Start live calls",
    text: "Choose how many calls run at once, how fast they play and which language they are in, then " +
      "select Start calls. The auditor decides after every turn, before the next one is spoken." },
  { view: "live", target: "live-counters", title: "Running totals",
    text: "Calls in progress, turns checked, calls blocked or sent to review, and the 99th-percentile time " +
      "the auditor needed per decision." },
  { view: "live", target: "live-board", title: "The switchboard",
    text: "One line per call. The lamp turns green (pass), amber (review) or red (block) and glows only when " +
      "it changes. The list scrolls on its own; select a line to open its case file." },
  { view: "live", target: "live-case", title: "Case file",
    text: "The conversation turn by turn, with each finding next to the turn that caused it: rule, severity, " +
      "masked evidence and the regulation or house policy it comes from." },
  { view: "tester", target: "tester-controls", title: "Check one call",
    text: "Pick one of the examples or paste a transcript, one line per turn starting with AGENT: or " +
      "CUSTOMER:. The customer record (rate, EMI, offers) lets the auditor check the figures." },
  { view: "tester", target: "tester-result", title: "The verdict",
    text: "Pass, review or block with a risk score. Offending words are underlined; hover a note to " +
      "see which words it refers to." },
  { view: "policy", target: "policy-editor", title: "Rules are data",
    text: "Each rule is YAML: what it checks, its severity and its legal source. Edit a threshold or a " +
      "phrase here; nothing is applied yet." },
  { view: "policy", target: "policy-actions", title: "Validate, preview, apply",
    text: "Validate checks the file. Preview impact audits 200 sample calls with the old and the new " +
      "rules and shows how verdicts move. Apply puts the new version in force without a restart." },
  { view: "metrics", target: "metrics-kpis", title: "How good is it",
    text: "Measured on calls the system never saw: critical violations missed, clean calls blocked, " +
      "the review load at 100,000 calls a day, latency and throughput." },
  { view: "metrics", target: "metrics-rules", title: "Per rule, with uncertainty",
    text: "Precision and recall for every rule. The whisker is the 95 % interval: a short whisker means " +
      "many examples, a long one means the number is still uncertain." },
  { view: null, target: "tour-start", title: "That's the tour",
    text: "Replay it any time from here. A good first step: open Transcript tester and check the " +
      "Hinglish wrong-rate example." },
];
const DONE_KEY = "callguard-tour-done";

let state = null;

function wait(selector, timeout = 2500) {
  return new Promise((resolve) => {
    const started = performance.now();
    const look = () => {
      const node = document.querySelector(selector);
      if (node && node.getBoundingClientRect().height > 0) resolve(node);
      else if (performance.now() - started > timeout) resolve(null);
      else requestAnimationFrame(look);
    };
    look();
  });
}

function place(node, spot, card) {
  node.scrollIntoView({ block: "center", behavior: "smooth" });
  const position = () => {
    const box = node.getBoundingClientRect();
    const pad = 6;
    const top = Math.max(4, box.top - pad);
    const left = Math.max(4, box.left - pad);
    Object.assign(spot.style, {
      top: `${top}px`, left: `${left}px`,
      width: `${Math.min(window.innerWidth - left - 4, box.width + 2 * pad)}px`,
      height: `${Math.min(window.innerHeight - top - 4, box.height + 2 * pad)}px`,
    });
    const width = card.offsetWidth;
    const height = card.offsetHeight;
    let cardTop;
    let cardLeft;
    const tall = box.height > window.innerHeight * 0.5;
    if (tall && box.right + width + 28 < window.innerWidth) {
      // Beside a tall target, near its top.
      cardLeft = box.right + 18;
      cardTop = Math.min(window.innerHeight - height - 12, Math.max(12, box.top + 24));
    } else {
      cardTop = box.bottom + 14;
      if (cardTop + height > window.innerHeight - 8) cardTop = box.top - height - 14;
      if (cardTop < 8) cardTop = Math.min(window.innerHeight - height - 8, Math.max(8, box.top + 12));
      cardLeft = Math.min(window.innerWidth - width - 12, Math.max(12, box.left));
    }
    Object.assign(card.style, { top: `${cardTop}px`, left: `${cardLeft}px` });
  };
  position();
  setTimeout(position, 350);
}

async function go(index) {
  if (!state) return;
  state.index = index;
  const step = STEPS[index];
  if (step.view && !location.hash.startsWith(`#${step.view}`)) location.hash = `#${step.view}`;
  const node = await wait(`[data-tour="${step.target}"], #${step.target}`);
  if (!state || state.index !== index) return;
  const { card, spot } = state;
  card.querySelector(".tour-step").textContent = `Step ${index + 1} of ${STEPS.length}`;
  card.querySelector("h3").textContent = step.title;
  card.querySelector("p").textContent = step.text;
  card.querySelector(".tour-dots").replaceChildren(...STEPS.map((_, i) => {
    const dot = document.createElement("span");
    if (i === index) dot.className = "on";
    return dot;
  }));
  card.querySelector("[data-act=back]").disabled = index === 0;
  card.querySelector("[data-act=next]").textContent = index === STEPS.length - 1 ? "Finish" : "Next";
  if (node) place(node, spot, card);
  card.querySelector("[data-act=next]").focus({ preventScroll: true });
}

export function endTour() {
  if (!state) return;
  state.spot.remove();
  state.card.remove();
  window.removeEventListener("keydown", state.keys);
  window.removeEventListener("resize", state.resize);
  localStorage.setItem(DONE_KEY, "1");
  state = null;
}

export function startTour() {
  endTour();
  const spot = document.createElement("div");
  spot.className = "tour-spot";
  const card = document.createElement("section");
  card.className = "tour-card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-label", "Guided tour");
  card.innerHTML = `<div class="tour-step"></div><h3></h3><p></p>
    <div class="tour-dots" aria-hidden="true"></div>
    <div class="row" style="margin-top:12px"><button class="ghost" data-act="skip">Skip tour</button>
    <span class="push"></span>
    <button data-act="back">Back</button><button class="primary" data-act="next">Next</button></div>`;
  document.body.append(spot, card);
  const keys = (event) => {
    if (event.key === "Escape") endTour();
    if (event.key === "ArrowRight") next();
    if (event.key === "ArrowLeft" && state && state.index > 0) go(state.index - 1);
  };
  const resize = () => { if (state) go(state.index); };
  state = { index: 0, spot, card, keys, resize };
  const next = () => {
    if (!state) return;
    if (state.index === STEPS.length - 1) endTour();
    else go(state.index + 1);
  };
  card.querySelector("[data-act=next]").addEventListener("click", next);
  card.querySelector("[data-act=back]").addEventListener("click", () => go(state.index - 1));
  card.querySelector("[data-act=skip]").addEventListener("click", endTour);
  window.addEventListener("keydown", keys);
  window.addEventListener("resize", resize);
  go(0);
}

// First visit: offer the tour once, unless a deep link asks for something else.
export function maybeStartTour() {
  if (!localStorage.getItem(DONE_KEY) && !location.hash.includes("?")) setTimeout(startTour, 700);
}
