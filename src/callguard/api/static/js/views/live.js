// Live wall: simulated calls as lines on a switchboard. A lamp glows only when its state changes.
import * as api from "../api.js";
import { caseFile, el } from "./casefile.js";

function percentile(values, q) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor((q / 100) * sorted.length))];
}

export function render(container) {
  const lines = new Map();
  const latencies = [];
  let socket = null;
  const counts = { active: 0, checked: 0, blocked: 0, review: 0 };

  const counter = (name) => el("div", { class: "counter" },
    el("span", { class: "value", "data-counter": name }, "0"), el("span", { class: "name" }, name));
  const counters = el("div", { class: "counters", "aria-live": "off" },
    counter("active"), counter("checked turns"), counter("blocked"), counter("in review"),
    counter("p99 ms"));
  const board = el("div", { class: "board" });
  const side = el("aside", { class: "panel", "aria-live": "polite" },
    el("p", { class: "empty" }, "Select a line to open its case file."));
  const message = el("p", { class: "muted" },
    "Start calls to watch the auditor decide every turn as it is spoken.");

  const setCounter = (name, value) => {
    container.querySelector(`[data-counter="${name}"]`).textContent = String(value);
  };
  const updateCounters = () => {
    setCounter("active", counts.active);
    setCounter("checked turns", counts.checked);
    setCounter("blocked", counts.blocked);
    setCounter("in review", counts.review);
    const p99 = percentile(latencies, 99);
    setCounter("p99 ms", p99 === null ? "–" : p99.toFixed(2));
  };

  const open = (line) => {
    side.replaceChildren(el("h2", {}, `Line ${line.number}: ${line.callId}`),
      el("p", { class: "muted" }, `Bot ${line.bot || "unknown"}, verdict so far ${line.verdict.toLowerCase()}`),
      caseFile(line.turns, line.findings));
  };

  const lineFor = (event) => {
    if (lines.has(event.call_id)) return lines.get(event.call_id);
    const lamp = el("span", { class: "lamp", "aria-hidden": "true" });
    const ticker = el("span", { class: "ticker" }, "ringing");
    const line = { number: lines.size + 1, callId: event.call_id, bot: event.bot_version,
      verdict: "PASS", turns: [], findings: [], lamp, ticker, state: null };
    line.node = el("button", { class: "line", onclick: () => open(line) }, lamp,
      el("span", { class: "meta" }, `Line ${line.number}, bot ${event.bot_version || "unknown"}`), ticker);
    board.append(line.node);
    lines.set(event.call_id, line);
    counts.active += 1;
    return line;
  };

  const setLamp = (line, verdict) => {
    if (line.state === verdict) return;
    line.state = verdict;
    line.lamp.className = `lamp verdict-${verdict} glow`;
    line.node.setAttribute("aria-label", `Line ${line.number}, ${verdict.toLowerCase()}`);
    setTimeout(() => line.lamp.classList.remove("glow"), 700);
  };

  const onEvent = (event) => {
    const line = lineFor(event);
    if (event.final) {
      counts.active -= 1;
      line.ticker.textContent = `call ended, ${event.verdict.toLowerCase()}`;
      setLamp(line, event.verdict);
      if (event.verdict === "BLOCK") counts.blocked += 1;
      if (event.verdict === "REVIEW") counts.review += 1;
    } else {
      counts.checked += 1;
      latencies.push(event.latency_ms);
      line.verdict = event.verdict;
      line.turns.push({ idx: event.turn, speaker: event.speaker, text: event.text });
      line.findings.push(...event.findings.map((f) => ({ ...f, turn_idx: event.turn, span: null,
        citation: "", details: {} })));
      line.ticker.textContent = `${event.speaker}: ${event.text}`;
      setLamp(line, event.verdict);
    }
    updateCounters();
  };

  const size = el("select", { "aria-label": "Number of calls" },
    ...[10, 50, 100].map((n) => el("option", { value: String(n) }, `${n} calls`)));
  size.value = "50";
  const speed = el("select", { "aria-label": "Speed" },
    ...[[10, "10× real time"], [50, "50× real time"], [200, "200× real time"]].map(
      ([v, label]) => el("option", { value: String(v) }, label)));
  speed.value = "50";
  const start = el("button", { class: "primary" }, "Start calls");
  const stop = el("button", { disabled: "" }, "Stop");
  const finish = (summary, error) => {
    start.disabled = false;
    stop.disabled = true;
    message.textContent = error || (summary
      ? `Done: ${summary.turns} turns in ${summary.seconds.toFixed(1)} s, decision p99 ` +
        `${summary.decision_ms.p99.value.toFixed(2)} ms in one server process.`
      : "Stopped.");
  };
  start.addEventListener("click", () => {
    lines.clear();
    board.replaceChildren();
    latencies.length = 0;
    Object.keys(counts).forEach((k) => { counts[k] = 0; });
    updateCounters();
    start.disabled = true;
    stop.disabled = false;
    message.textContent = "Calls are running.";
    socket = api.stream(Number(size.value), Number(speed.value), onEvent, finish);
  });
  stop.addEventListener("click", () => { if (socket) socket.close(); finish(null); });

  container.append(
    el("h1", {}, "Live wall"),
    el("section", { class: "panel" }, el("div", { class: "row" }, size, speed, start, stop),
      message, counters),
    el("div", { class: "split" }, el("section", { class: "panel" }, board), side),
  );
  if (location.hash.includes("?start")) start.click();
  return () => { if (socket) socket.close(); };
}
