// The case file: numbered turns, speaker, text with underlined evidence, findings as margin notes.

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

const SEVERITY_STATE = { CRITICAL: "BLOCK", HIGH: "REVIEW", MEDIUM: "REVIEW", LOW: "PASS", INFO: "PASS" };

function highlighted(text, findings) {
  const spans = findings.filter((f) => f.span).sort((a, b) => a.finding.span[0] - b.finding.span[0]);
  const parts = [];
  let at = 0;
  for (const { finding, id } of spans) {
    const [start, end] = finding.span;
    if (start < at) continue;
    parts.push(text.slice(at, start));
    parts.push(el("mark", { class: `verdict-${SEVERITY_STATE[finding.severity]}`, "data-note": id },
      text.slice(start, end)));
    at = end;
  }
  parts.push(text.slice(at));
  return parts;
}

function link(container, id, on) {
  container.querySelectorAll(`[data-note="${id}"]`).forEach((n) => n.classList.toggle("linked", on));
}

// turns: [{idx, speaker, text}] with masked text; findings: verdict findings.
export function caseFile(turns, findings) {
  const grid = el("div", { class: "casefile", role: "table", "aria-label": "Case file" });
  const byTurn = new Map();
  const callWide = [];
  findings.forEach((finding, i) => {
    const entry = { finding, id: `n${i}`, span: Boolean(finding.span) };
    if (finding.turn_idx === null || finding.turn_idx === undefined) callWide.push(entry);
    else byTurn.set(finding.turn_idx, [...(byTurn.get(finding.turn_idx) || []), entry]);
  });
  const note = ({ finding, id }) => el("div", {
    class: `note verdict-${SEVERITY_STATE[finding.severity]}`, "data-note": id, tabindex: "0",
    onmouseenter: () => link(grid, id, true), onmouseleave: () => link(grid, id, false),
    onfocus: () => link(grid, id, true), onblur: () => link(grid, id, false),
  }, el("span", { class: "rule" }, `${finding.rule_id} `),
  el("span", { class: "tag" }, finding.severity.toLowerCase()), el("br"),
  finding.details && finding.details.reason ? `${finding.details.reason}. ` : "",
  finding.evidence ? `“${finding.evidence}” ` : "", el("br"),
  el("span", { class: "cite" }, finding.citation));
  for (const turn of turns) {
    const notes = byTurn.get(turn.idx) || [];
    grid.append(
      el("div", { class: "gutter" }, String(turn.idx)),
      el("div", { class: `speaker ${turn.speaker}` }, turn.speaker),
      el("div", { class: "text" }, ...highlighted(turn.text, notes)),
      el("div", { class: "notes" }, ...notes.map(note)),
    );
  }
  const wrapper = el("div", {}, grid);
  if (callWide.length) {
    wrapper.append(el("h3", { style: "margin-top:16px" }, "Findings about the whole call"),
      ...callWide.map(note));
  }
  return wrapper;
}

export function banner(verdict) {
  return el("div", { class: `banner verdict-${verdict.verdict}` },
    el("span", { class: "label" }, verdict.verdict.toLowerCase()),
    el("span", { class: "num" }, `risk score ${verdict.risk_score.toFixed(1)}`),
    el("span", { class: "muted" },
      `${verdict.findings.length} finding${verdict.findings.length === 1 ? "" : "s"}, policy ` +
      `${verdict.policy_pack_sha.slice(0, 12)}, model ${verdict.model_sha}`));
}
