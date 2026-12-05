// Metrics: the latest report of `make run`, drawn with inline SVG.
import * as api from "../api.js";
import { el, pageHead, segmented } from "./casefile.js";

const NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  node.append(...children);
  return node;
}
const pct = (v, d = 1) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(d)} %`);

function kpi(name, value, note, unit) {
  return el("div", { class: "kpi" },
    el("span", { class: "value" }, value, unit ? el("span", { class: "unit" }, unit) : null),
    el("div", { class: "name" }, name), note ? el("div", { class: "muted" }, note) : null);
}

// Horizontal bars with 95 % whiskers, one row per rule, for precision and recall side by side.
function ruleBars(perRule) {
  const rows = Object.entries(perRule);
  const rowH = 22, left = 120, width = 260, gap = 40, top = 24;
  const chart = svg("svg", { width: left + 2 * width + gap + 10, height: top + rows.length * rowH + 10,
    role: "img", "aria-label": "Precision and recall per rule with 95 % intervals" });
  ["Precision", "Recall"].forEach((label, c) => chart.append(svg("text",
    { x: left + c * (width + gap), y: 14 }, `${label} (95 % interval)`)));
  rows.forEach(([rule, r], i) => {
    const y = top + i * rowH;
    chart.append(svg("text", { x: 0, y: y + 14 }, rule));
    [["precision", "precision_ci95"], ["recall", "recall_ci95"]].forEach(([key, ci], c) => {
      const x0 = left + c * (width + gap);
      chart.append(svg("rect", { x: x0, y: y + 4, width, height: 12, fill: "#EDEFF2" }));
      if (r[key] !== null) {
        chart.append(svg("rect", { class: "bar", x: x0, y: y + 4, width: r[key] * width, height: 12 }));
        chart.append(svg("line", { class: "whisker", x1: x0 + r[ci][0] * width, x2: x0 + r[ci][1] * width,
          y1: y + 10, y2: y + 10, "stroke-width": 2 }));
      }
      chart.append(svg("title", {}, `${rule}: ${key} ${pct(r[key])}`));
    });
  });
  return chart;
}

function reliability(bins) {
  const size = 220, pad = 30;
  const chart = svg("svg", { width: size + 2 * pad, height: size + 2 * pad, role: "img",
    "aria-label": "Reliability diagram of the shipped semantic model on test" });
  chart.append(svg("line", { class: "axis", x1: pad, y1: pad + size, x2: pad + size, y2: pad }));
  chart.append(svg("text", { x: pad, y: size + 2 * pad - 4 }, "predicted probability"));
  chart.append(svg("text", { x: 2, y: 14 }, "observed rate"));
  bins.filter((b) => b.count).forEach((b) => {
    chart.append(svg("circle", { cx: pad + b.mean_probability * size, cy: pad + (1 - b.observed_rate) * size,
      r: Math.min(10, 2 + Math.log10(b.count) * 2), class: "bar" },
    svg("title", {}, `${b.count} predictions, mean ${b.mean_probability.toFixed(2)}, observed ${b.observed_rate.toFixed(2)}`)));
  });
  return chart;
}

function latency(perTurn) {
  const names = ["p50", "p95", "p99"];
  const max = Math.max(...names.map((n) => perTurn[n].ci95[1]));
  const width = 300, rowH = 26;
  const chart = svg("svg", { width: width + 120, height: names.length * rowH + 10, role: "img",
    "aria-label": "Latency per turn percentiles with bootstrap intervals" });
  names.forEach((n, i) => {
    const y = i * rowH;
    const v = perTurn[n];
    chart.append(svg("text", { x: 0, y: y + 16 }, n),
      svg("rect", { class: "bar", x: 40, y: y + 6, width: (v.value / max) * width, height: 12 }),
      svg("line", { class: "whisker", x1: 40 + (v.ci95[0] / max) * width, x2: 40 + (v.ci95[1] / max) * width,
        y1: y + 12, y2: y + 12, "stroke-width": 2 }),
      svg("text", { x: 50 + width, y: y + 16 }, `${v.value.toFixed(2)} ms`));
  });
  return chart;
}

function drift(section) {
  const versions = Object.entries(section.versions);
  const width = 80, height = 160, pad = 30;
  const max = Math.max(...versions.map(([, r]) => Math.max(r.ci95[1], r.alert_limit)), 0.01);
  const chart = svg("svg", { width: pad + versions.length * (width + 20), height: height + 2 * pad,
    role: "img", "aria-label": "Flagged share per bot version with alert limits" });
  versions.forEach(([version, r], i) => {
    const x = pad + i * (width + 20);
    const y = (v) => pad + (1 - v / max) * height;
    chart.append(svg("rect", { class: "bar", x, y: y(r.rate), width, height: height + pad - y(r.rate) }),
      svg("line", { class: "whisker", x1: x + width / 2, x2: x + width / 2, y1: y(r.ci95[0]), y2: y(r.ci95[1]), "stroke-width": 2 }),
      svg("line", { class: "alert", x1: x - 4, x2: x + width + 4, y1: y(r.alert_limit), y2: y(r.alert_limit), "stroke-width": 2 }),
      svg("text", { x, y: height + 2 * pad - 4 }, `${version}${r.alert ? " alert" : ""}`),
      svg("text", { x, y: y(r.rate) - 4 }, pct(r.rate, 0)));
  });
  return chart;
}

export function render(container) {
  const body = el("div", {}, el("p", { class: "muted" }, "Loading the latest report..."));
  const which = segmented("Data set", [["test", "Test split"], ["blind", "Blind set"]], "test");
  container.append(pageHead("Metrics", "Numbers of the latest `make run`, measured on calls the system never " +
    "saw. Test is unseen phrasing; blind was written by other people.", which.node), body);
  let latest = null;
  which.node.addEventListener("click", () => latest && draw(latest));
  const draw = (report) => {
    if (!report || !report.sections || !report.sections.detection) {
      body.replaceChildren(el("p", { class: "empty" },
        "No report yet. Run `make run`, then reload this page to see its numbers."));
      return;
    }
    const s = report.sections;
    const blind = s.detection.blind;
    const split = which.value() === "blind" && blind && !blind.skipped ? "blind" : "test";
    const test = s.detection[split];
    const perf = s.performance;
    const p99 = perf.latency_one_core.per_turn_ms.p99;
    body.replaceChildren(
      el("p", { class: "muted" }, `Run ${report.run_id}, ${split === "test" ? "test split (family B)" : "blind set"}, ${test.calls} calls, policy ` +
        `${report.environment.policy_sha256.slice(0, 12)}, model ${report.environment.model_sha}.`),
      el("div", { class: "kpis", "data-tour": "metrics-kpis" },
        kpi("Critical miss rate", pct(test.critical_miss_rate.value),
          `95 % interval ${pct(test.critical_miss_rate.ci95[0])} to ${pct(test.critical_miss_rate.ci95[1])}`),
        kpi("False blocks on clean calls", pct(test.false_block_rate_clean.value)),
        kpi("Reviews per day", test.review_load_per_day.reviews.toLocaleString("en-IN"), "at 100,000 calls a day"),
        kpi("p99 per turn", p99.value.toFixed(2), "one core", "ms"),
        kpi("Throughput", Math.round(perf.throughput.turns_per_s).toLocaleString("en-IN"),
          `${perf.throughput.workers} workers`, "turns/s")),
      el("section", { class: "panel", "data-tour": "metrics-rules" }, el("h2", {}, `Per rule on ${split}`),
        el("div", { class: "chart-wrap" }, ruleBars(test.per_rule))),
      el("div", { class: "split" },
        el("section", { class: "panel" }, el("h2", {}, "Latency per turn"), latency(perf.latency_one_core.per_turn_ms)),
        el("section", { class: "panel" }, el("h2", {}, "Drift per bot version"),
          el("p", { class: "muted" }, `Dashed line: ${s.drift.rule}, baseline ${s.drift.baseline}.`), drift(s.drift))),
      s.semantic && s.semantic.ablation_test
        ? el("section", { class: "panel" }, el("h2", {}, "Calibration of the semantic model on test"),
          reliability(s.semantic.ablation_test.reliability_selected_test))
        : el("section", { class: "panel" }, el("p", { class: "empty" }, "No semantic model was trained.")),
    );
  };
  api.metrics().then(({ report }) => {
    latest = report;
    draw(report);
  }).catch((error) => body.replaceChildren(el("p", { class: "error" }, error.message)));
}
