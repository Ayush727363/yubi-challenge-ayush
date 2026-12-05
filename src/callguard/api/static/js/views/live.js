// Live wall: simulated calls as lines on a switchboard. A lamp glows only when its state changes.
import * as api from "../api.js";
import { caseFile, el, pageHead, segmented } from "./casefile.js";

function percentile(values, q) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor((q / 100) * sorted.length))];
}

const COUNTERS = [["active", "calls in progress"], ["checked", "turns checked"],
  ["blocked", "calls blocked"], ["review", "calls in review"], ["p99", "p99 ms per decision"]];

export function render(container) {
  const lines = new Map();
  const latencies = [];
  let socket = null;
  let selected = null;
  const counts = { active: 0, checked: 0, blocked: 0, review: 0 };

  const counters = el("div", { class: "counters", "aria-live": "off", "data-tour": "live-counters" },
    ...COUNTERS.map(([key, name]) => el("div", { class: "counter" },
      el("span", { class: "value", "data-counter": key }, key === "p99" ? "–" : "0"),
      el("span", { class: "name" }, name))));
  const board = el("div", { class: "board" });
  const boardCount = el("span", { class: "muted" }, "no calls yet");
  const caseBody = el("div", { class: "scroll", "aria-live": "polite" },
    el("div", { class: "empty" }, el("strong", {}, "No line selected"),
      "Start calls, then select a line on the switchboard to follow its conversation here."));
  const caseTitle = el("h2", {}, "Case file");
  const message = el("p", { class: "muted", style: "margin:10px 0 0" },
    "Start calls to watch the auditor decide every turn as it is spoken.");

  const setCounter = (key, value) => {
    container.querySelector(`[data-counter="${key}"]`).textContent = String(value);
  };
  const updateCounters = () => {
    setCounter("active", counts.active);
    setCounter("checked", counts.checked.toLocaleString("en-IN"));
    setCounter("blocked", counts.blocked);
    setCounter("review", counts.review);
    const p99 = percentile(latencies, 99);
    setCounter("p99", p99 === null ? "–" : p99.toFixed(2));
    boardCount.textContent = `${lines.size} line${lines.size === 1 ? "" : "s"}`;
  };

  const showCase = (line) => {
    caseTitle.textContent = `Line ${line.number}: ${line.callId}`;
    const atBottom = caseBody.scrollHeight - caseBody.scrollTop - caseBody.clientHeight < 40;
    caseBody.replaceChildren(
      el("p", { class: "muted", style: "margin:0 0 10px" },
        `Bot ${line.bot || "unknown"}, ${line.ended ? "call ended" : "call in progress"}, verdict ` +
        `${line.verdict.toLowerCase()}`),
      caseFile(line.turns, line.findings, { compact: true }));
    if (atBottom) caseBody.scrollTop = caseBody.scrollHeight;
  };
  const open = (line) => {
    if (selected) selected.node.setAttribute("aria-pressed", "false");
    selected = line;
    line.node.setAttribute("aria-pressed", "true");
    showCase(line);
    caseBody.scrollTop = 0;
  };

  const lineFor = (event) => {
    if (lines.has(event.call_id)) return lines.get(event.call_id);
    const lamp = el("span", { class: "lamp", "aria-hidden": "true" });
    const ticker = el("span", { class: "ticker" }, "ringing");
    const stateLabel = el("span", { class: "state" }, "");
    const line = { number: lines.size + 1, callId: event.call_id, bot: event.bot_version,
      verdict: "PASS", turns: [], findings: [], lamp, ticker, stateLabel, state: null, ended: false };
    line.node = el("button", { class: "line", "aria-pressed": "false", onclick: () => open(line) }, lamp,
      el("span", { class: "meta" }, `Line ${line.number}, bot ${event.bot_version || "unknown"}`),
      stateLabel, ticker);
    board.append(line.node);
    lines.set(event.call_id, line);
    counts.active += 1;
    return line;
  };

  const setLamp = (line, verdict) => {
    line.stateLabel.textContent = verdict.toLowerCase();
    if (line.state === verdict) return;
    line.state = verdict;
    line.lamp.className = `lamp verdict-${verdict} glow`;
    line.node.setAttribute("aria-label", `Line ${line.number}, ${verdict.toLowerCase()}`);
    setTimeout(() => line.lamp.classList.remove("glow"), 700);
  };

  const onEvent = (event) => {
    const line = lineFor(event);
    if (event.final) {
      if (line.ended) return; // a call's end is counted once
      counts.active = Math.max(0, counts.active - 1);
      line.ended = true;
      line.verdict = event.verdict;
      line.ticker.textContent = `call ended, ${event.verdict.toLowerCase()}`;
      setLamp(line, event.verdict);
      if (event.verdict === "BLOCK") counts.blocked += 1;
      if (event.verdict === "REVIEW") counts.review += 1;
    } else {
      counts.checked += 1;
      latencies.push(event.latency_ms);
      line.verdict = event.verdict;
      line.turns.push({ idx: event.turn, speaker: event.speaker, text: event.text });
      line.findings.push(...event.findings);
      line.ticker.textContent = `${event.speaker}: ${event.text}`;
      setLamp(line, event.verdict);
    }
    if (line === selected) showCase(line);
    updateCounters();
  };

  const size = el("select", { "aria-label": "Number of calls" },
    ...[10, 50, 100].map((n) => el("option", { value: String(n) }, `${n} calls`)));
  size.value = "50";
  const speed = el("select", { "aria-label": "Speed" },
    ...[[10, "10× real time"], [50, "50× real time"], [200, "200× real time"]].map(
      ([v, label]) => el("option", { value: String(v) }, label)));
  speed.value = "50";
  const language = segmented("Language of the calls", [["all", "All"], ["en", "English"], ["hi-en", "Hinglish"]], "all");
  const start = el("button", { class: "primary" }, "Start calls");
  const stop = el("button", { disabled: "" }, "Stop");
  const finish = (summary, error) => {
    start.disabled = false;
    stop.disabled = true;
    message.textContent = error || (summary
      ? `Done: ${summary.calls} calls, ${summary.turns} turns in ${summary.seconds.toFixed(1)} s; ` +
        `decision p99 ${summary.decision_ms.p99.value.toFixed(2)} ms in one server process.`
      : "Stopped. Select Start calls to run again.");
  };
  start.addEventListener("click", () => {
    if (socket) socket.close();
    lines.clear();
    selected = null;
    board.replaceChildren();
    latencies.length = 0;
    Object.keys(counts).forEach((k) => { counts[k] = 0; });
    updateCounters();
    start.disabled = true;
    stop.disabled = false;
    message.textContent = "Calls are running. Select a line to follow it.";
    socket = api.stream(Number(size.value), Number(speed.value), language.value(), onEvent, finish);
  });
  stop.addEventListener("click", () => { if (socket) socket.close(); finish(null); });

  container.append(
    pageHead("Live wall", "Simulated calls replayed at speed. The auditor judges every turn as it arrives, " +
      "the way it would guard a real agent."),
    el("section", { class: "panel" },
      el("div", { class: "row", "data-tour": "live-controls" }, size, speed, language.node, start, stop),
      message, counters),
    el("div", { class: "wall" },
      el("section", { class: "panel", "data-tour": "live-board" },
        el("div", { class: "panel-head" }, el("h2", {}, "Switchboard"), boardCount),
        el("div", { class: "scroll" }, board)),
      el("section", { class: "panel", "data-tour": "live-case" },
        el("div", { class: "panel-head" }, caseTitle), caseBody)),
  );
  if (location.hash.includes("?start")) start.click();
  return () => { if (socket) socket.close(); };
}
