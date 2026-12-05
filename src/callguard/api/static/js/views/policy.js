// Policy lab: edit a policy file, validate it, preview its impact on the sample calls, apply it.
import * as api from "../api.js";
import { refreshStatus, toast } from "../main.js";
import { el, pageHead } from "./casefile.js";

const LEVELS = ["PASS", "REVIEW", "BLOCK"];

function matrix(result) {
  const table = el("table", { "aria-label": "Verdicts before (rows) and after (columns)" },
    el("thead", {}, el("tr", {}, el("th", {}, "Before \\ after"),
      ...LEVELS.map((l) => el("th", { class: "num" }, l.toLowerCase())))),
    el("tbody", {}, ...LEVELS.map((old) => el("tr", {}, el("th", {}, old.toLowerCase()),
      ...LEVELS.map((now) => el("td", { class: "num" }, String(result.matrix[old][now])))))));
  const examples = result.examples.length
    ? el("table", {}, el("thead", {}, el("tr", {}, ...["Call", "Before", "After", "Rules added",
      "Rules removed", "Evidence"].map((h) => el("th", {}, h)))),
    el("tbody", {}, ...result.examples.map((e) => el("tr", {}, el("td", {}, e.call_id),
      el("td", {}, el("span", { class: `tag verdict-${e.old}` }, e.old.toLowerCase())),
      el("td", {}, el("span", { class: `tag verdict-${e.new}` }, e.new.toLowerCase())),
      el("td", {}, e.added.join(", ") || (e.removed.length ? "" : "verdict only")),
      el("td", {}, e.removed.join(", ")),
      el("td", {}, e.evidence.join("; "))))))
    : el("p", { class: "muted" }, "No call changes its verdict or its rules.");
  return el("div", {},
    el("p", {}, `${result.changed} of ${result.calls} sample calls change their verdict.`),
    table, el("h3", { style: "margin-top:16px" }, "Examples"), examples);
}

export function render(container) {
  const files = el("select", { "aria-label": "Policy file" });
  const numbers = el("pre", { "aria-hidden": "true" });
  const editor = el("textarea", { spellcheck: "false", "aria-label": "Policy YAML" });
  const output = el("div", { "aria-live": "polite" }, el("p", { class: "empty" },
    "Edit a rule, then validate it and preview its impact before you apply it."));
  const history = el("ol", { class: "muted" });
  let original = {};

  const syncNumbers = () => {
    const count = editor.value.split("\n").length;
    numbers.textContent = Array.from({ length: count }, (_, i) => i + 1).join("\n");
    numbers.scrollTop = editor.scrollTop;
  };
  editor.addEventListener("input", syncNumbers);
  editor.addEventListener("scroll", () => { numbers.scrollTop = editor.scrollTop; });

  const edited = () => ({ [files.value]: editor.value });
  const busy = async (button, work) => {
    button.disabled = true;
    try { await work(); } catch (error) {
      output.replaceChildren(el("p", { class: "error" }, error.message));
    } finally { button.disabled = false; }
  };

  const validate = el("button", {}, "Validate");
  validate.addEventListener("click", () => busy(validate, async () => {
    const result = await api.validatePolicy(edited());
    output.replaceChildren(result.valid
      ? el("p", {}, `Valid. The new policy version would be ${result.sha.slice(0, 12)}.`)
      : el("div", {}, el("p", { class: "error" }, "The policy is not valid. Fix these problems:"),
        el("ul", {}, ...result.errors.map((e) => el("li", { class: "error" }, e)))));
  }));
  const preview = el("button", {}, "Preview impact");
  preview.addEventListener("click", () => busy(preview, async () => {
    output.replaceChildren(el("p", { class: "muted" }, "Checking the 200 sample calls with both versions..."));
    output.replaceChildren(matrix(await api.previewPolicy(edited())));
  }));
  const apply = el("button", { class: "primary" }, "Apply policy");
  apply.addEventListener("click", () => busy(apply, async () => {
    if (!confirm(`Apply the edited ${files.value} to every call checked from now on?`)) return;
    const result = await api.applyPolicy(edited());
    toast(`Policy applied — version ${result.sha.slice(0, 12)}`);
    showHistory(result.history);
    original[files.value] = editor.value;
    refreshStatus();
  }));
  const reset = el("button", {}, "Undo edits");
  reset.addEventListener("click", () => { editor.value = original[files.value]; syncNumbers(); });

  const showHistory = (entries) => history.replaceChildren(...entries.slice().reverse().map((h) =>
    el("li", {}, el("code", {}, h.sha.slice(0, 12)), ` ${h.note}, ${h.applied_at}`)));

  api.policies().then((data) => {
    original = { ...data.files };
    files.replaceChildren(...Object.keys(data.files).map((name) => el("option", { value: name }, name)));
    files.value = data.files["thresholds.yaml"] !== undefined ? "thresholds.yaml" : Object.keys(data.files)[0];
    editor.value = data.files[files.value];
    syncNumbers();
    showHistory(data.history);
    if (location.hash.includes("?preview")) {
      editor.value = editor.value.replace("medium_review_count: 2", "medium_review_count: 1");
      preview.click();
    }
  }).catch((error) => output.replaceChildren(el("p", { class: "error" }, error.message)));
  files.addEventListener("change", () => { editor.value = original[files.value]; syncNumbers(); });

  container.append(
    pageHead("Policy lab", "Rules are data. Change one, see on 200 sample calls how verdicts would move, " +
      "then put the new version in force without a restart."),
    el("div", { class: "split" },
      el("section", { class: "panel" },
        el("div", { class: "row", "data-tour": "policy-actions" }, el("label", {}, "File "), files, validate,
          preview, reset, el("span", { class: "push" }), apply),
        el("div", { class: "spacer" }), el("div", { class: "editor", "data-tour": "policy-editor" }, numbers, editor)),
      el("div", {},
        el("section", { class: "panel" }, el("h2", {}, "Result"), output),
        el("section", { class: "panel" }, el("h2", {}, "Applied versions"), history))),
  );
}
