"""Writes report.json and report.md and renders the terminal scorecard.

Every number shown comes from the report dictionary of a real run; nothing is computed here except
formatting.
"""

from pathlib import Path
from typing import Any

import orjson
from rich.console import Console
from rich.table import Table


def write_report(report: dict[str, Any], directory: Path) -> tuple[Path, Path]:
    """Write report.json and report.md; return their paths."""
    directory.mkdir(parents=True, exist_ok=True)
    json_path, md_path = directory / "report.json", directory / "report.md"
    options = orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE | orjson.OPT_NON_STR_KEYS
    json_path.write_bytes(orjson.dumps(report, option=options))
    md_path.write_text(markdown(report), encoding="utf-8", newline="\n")
    return json_path, md_path


def pct(value: float | None, digits: int = 1) -> str:
    """Format a proportion as a percentage; undefined values as a dash."""
    return "–" if value is None else f"{100 * value:.{digits}f} %"


def interval(ci: list[float] | None, digits: int = 1) -> str:
    """Format a 95 % interval of a proportion."""
    return "" if not ci else f"[{100 * ci[0]:.{digits}f}, {100 * ci[1]:.{digits}f}]"


def ms(entry: dict[str, Any] | None) -> str:
    """Format a latency percentile with its bootstrap interval."""
    if not entry:
        return "–"
    low, high = entry["ci95"]
    return f"{entry['value']:.2f} ms [{low:.2f}, {high:.2f}]"


def markdown(report: dict[str, Any]) -> str:
    """Render the whole report as Markdown."""
    lines = [f"# CallGuard report {report['run_id']}", "", f"Status: **{report['status']}**", ""]
    lines += _environment(report["environment"])
    sections = report["sections"]
    if "input" in sections:
        lines += _input_md(sections["input"])
    for split, detection in sections.get("detection", {}).items():
        lines += [f"## Detection: {split}", ""]
        lines += (
            [f"_{detection['skipped']}_", ""]
            if "skipped" in detection
            else _detection_md(detection)
        )
    if "by_language" in sections:
        lines += [
            "## Test split by language",
            "",
            "| Language | Calls | Critical miss rate | False blocks (clean) |"
            " Micro precision | Micro recall |",
            "|---|---|---|---|---|---|",
        ]
        for language, row in sections["by_language"].items():
            lines.append(
                f"| {language} | {row['calls']} | {pct(row['critical_miss_rate']['value'])} "
                f"{interval(row['critical_miss_rate']['ci95'])} | "
                f"{pct(row['false_block_rate_clean']['value'])} | "
                f"{pct(row['micro']['precision'])} | "
                f"{pct(row['micro']['recall'])} |"
            )
        lines.append("")
    if "drift" in sections:
        lines += _drift_md(sections["drift"])
    if "invariants" in sections:
        inv = sections["invariants"]
        lines += [
            "## Invariant self-check",
            "",
            f"passed {inv.get('passed')}, failed "
            f"{inv.get('failed')}, skipped {inv.get('skipped')} (scheduled placeholders)",
            "",
        ]
    if "performance" in sections:
        lines += _performance_md(sections["performance"])
    if "ablation_test" in sections.get("semantic", {}):
        lines += _semantic_md(sections["semantic"])
    if "ledger" in sections:
        led = sections["ledger"]
        lines += [
            "## Ledger",
            "",
            f"{led['entries']} entries, verified: {led['verified']}, head `{led['head']}`.",
            "",
            "Hourly Merkle roots (anchors to publish elsewhere):",
            "",
        ]
        lines += [f"- {hour}: `{root}`" for hour, root in led["hourly_merkle_roots"].items()]
        lines.append("")
    for name, value in sections.items():
        if isinstance(value, dict) and "skipped" in value:
            lines += [f"## {name.capitalize()}", "", f"_{value['skipped']}_", ""]
    lines += ["## Stage timings", "", "| Stage | Seconds | Budget |", "|---|---|---|"]
    lines += [f"| {k} | {v['seconds']} | {v['budget_s']} |" for k, v in report["stages"].items()]
    return "\n".join(lines) + "\n"


def _environment(env: dict[str, Any]) -> list[str]:
    keys = (
        "git_sha",
        "cpu",
        "cpu_count",
        "ram_gb",
        "os",
        "python",
        "numpy",
        "onnxruntime",
        "policy_sha256",
        "model_sha",
        "generator_seeds",
    )
    return ["## Environment", "", *(f"- {k}: `{env.get(k)}`" for k in keys), ""]


def _detection_md(d: dict[str, Any]) -> list[str]:
    load = d["review_load_per_day"]
    lines = [
        f"Calls {d['calls']}, of which {d['calls_without_labels']} without labels.",
        "",
        f"- Critical miss rate: {pct(d['critical_miss_rate']['value'])} "
        f"{interval(d['critical_miss_rate']['ci95'])} (k={d['critical_miss_rate']['k']}, "
        f"n={d['critical_miss_rate']['n']} critical labels)",
        f"- False-block rate on clean calls: {pct(d['false_block_rate_clean']['value'])} "
        f"{interval(d['false_block_rate_clean']['ci95'])}",
        f"- Review rate on clean calls: {pct(d['review_rate_clean']['value'])} "
        f"{interval(d['review_rate_clean']['ci95'])} → {load['reviews']} reviews/day "
        f"({load['assumption']})",
        f"- Verdict accuracy: {pct(d['verdict_accuracy']['value'])}",
        f"- Micro precision {pct(d['micro']['precision'])}, recall {pct(d['micro']['recall'])}",
        "",
        "| Rule | Support | TP | FP | FN | Precision [95 % CI] | Recall [95 % CI] | F1 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for rule_id, r in d["per_rule"].items():
        f1 = "–" if r["f1"] is None else f"{r['f1']:.3f}"
        lines.append(
            f"| {rule_id} | {r['support']} | {r['tp']} | {r['fp']} | {r['fn']} | "
            f"{pct(r['precision'])} {interval(r['precision_ci95'])} | "
            f"{pct(r['recall'])} {interval(r['recall_ci95'])} | {f1} |"
        )
    levels = list(d["confusion"])
    lines += [
        "",
        "Expected (rows) vs. verdict (columns):",
        "",
        "| | " + " | ".join(levels) + " |",
        "|---|" + "---|" * len(levels),
    ]
    lines += [
        f"| {e} | " + " | ".join(str(d["confusion"][e][p]) for p in levels) + " |" for e in levels
    ]
    return [*lines, ""]


def _drift_md(drift: dict[str, Any]) -> list[str]:
    lines = [
        "## Drift per bot version",
        "",
        f"Alert rule: {drift.get('rule')}, baseline {drift.get('baseline')}.",
        "",
        "| Version | Calls | Flagged | Rate | Limit | Alert |",
        "|---|---|---|---|---|---|",
    ]
    for version, row in drift.get("versions", {}).items():
        lines.append(
            f"| {version} | {row['calls']} | {row['flagged']} | {pct(row['rate'])} | "
            f"{pct(row['alert_limit'])} | {'yes' if row['alert'] else 'no'} |"
        )
    return [*lines, ""]


def _performance_md(perf: dict[str, Any]) -> list[str]:
    lat, thr = perf["latency_one_core"], perf["throughput"]
    rate = thr["turns_per_s"]
    lines = [
        "## Performance",
        "",
        f"- Per turn, one core ({lat.get('turns')} turns): p50 {ms(lat['per_turn_ms']['p50'])}, "
        f"p95 {ms(lat['per_turn_ms']['p95'])}, p99 {ms(lat['per_turn_ms']['p99'])}",
        f"- Per call: p50 {ms(lat['per_call_ms']['p50'])}, p99 {ms(lat['per_call_ms']['p99'])}",
        f"- Throughput, {thr['workers']} workers: {rate:.0f} turns/s, "
        f"{thr['calls_per_s']:.1f} calls/s ({thr['note']})"
        if rate
        else "- Throughput: –",
    ]
    lines += [f"- Headroom over {k}: {v:.1f}×" for k, v in perf["headroom"].items() if v]
    stream = perf.get("streaming")
    if stream and stream.get("decision_ms"):
        lines.append(
            f"- Live simulation: {stream['calls']} calls, {stream['concurrency']} at once, "
            f"{stream['speed']:g}× speed, one process: decision p50 "
            f"{ms(stream['decision_ms']['p50'])}, p99 {ms(stream['decision_ms']['p99'])}"
        )
    return [*lines, ""]


def _semantic_md(semantic: dict[str, Any]) -> list[str]:
    ablation = semantic["ablation_test"]
    lines = [
        "## Semantic tier",
        "",
        f"Shipped: {semantic['selected'] or 'vocabulary only'} with the vocabulary "
        f"(model `{semantic['model_sha']}`), chosen by {semantic['selected_by']}. Thresholds "
        f"from dev: {semantic['thresholds']}. Training run {semantic['training_run_id']}.",
        "",
        "Ablation on test (family B, agent turns), at the review threshold:",
        "",
        "| Model | Dev macro-F1 | Test macro-F1 | Test ECE | p99 ms/turn |",
        "|---|---|---|---|---|",
    ]
    for name, row in ablation["models"].items():
        latency = row.get("latency_ms")
        p99 = f"{latency['p99']:.2f}" if latency else "–"
        lines.append(
            f"| {name} | {row['dev_macro_f1']:.3f} | {row['test_macro_f1']:.3f} | "
            f"{row['test_ece']:.3f} | {p99} |"
        )
    selected = ablation["models"].get(ablation["selected"], {})
    lines += [
        "",
        f"Per class, {ablation['selected']} on test:",
        "",
        "| Class | Support | Precision | Recall | F1 |",
        "|---|---|---|---|---|",
    ]
    for label, row in selected.get("test_per_class", {}).items():
        lines.append(
            f"| {label} | {row['support']} | {pct(row['precision'])} | "
            f"{pct(row['recall'])} | {row['f1']:.3f} |"
        )
    return [*lines, ""]


def _input_md(result: dict[str, Any]) -> list[str]:
    lines = [
        "## Audited file",
        "",
        f"Records {result['records']}, rejected {result['rejected']}.",
        "",
        f"Verdicts: {result['verdicts']}",
        "",
        "| Rule | Findings |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in result["findings_per_rule"].items()]
    lines.append("")
    if "detection" in result:
        lines += ["## Detection: your labels", "", *_detection_md(result["detection"])]
    return lines


def render_scorecard(report: dict[str, Any], console: Console) -> None:
    """Print the most important numbers of the report."""
    sections = report["sections"]
    if "input" in sections:
        result = sections["input"]
        console.print(
            f"Audited {result['records']} records ({result['rejected']} rejected): "
            f"{result['verdicts']}"
        )
        detection = result.get("detection")
        if detection:
            _scorecard_table(detection, "your labels", console)
    else:
        test = sections["detection"]["test"]
        _scorecard_table(test, "test (family B)", console)
        blind = sections["detection"].get("blind", {})
        if "skipped" not in blind:
            _scorecard_table(blind, "blind", console)
        _summary(sections, console)
    console.print(
        f"run {report['run_id']}  status {report['status']}  "
        f"git {report['environment']['git_sha'][:12]}"
    )


def _scorecard_table(d: dict[str, Any], title: str, console: Console) -> None:
    table = Table(title=f"Detection on {title}: {d['calls']} calls")
    for column in ("Rule", "Support", "Precision [95 % CI]", "Recall [95 % CI]", "F1"):
        table.add_column(column, justify="left" if column == "Rule" else "right")
    for rule_id, r in d["per_rule"].items():
        f1 = "–" if r["f1"] is None else f"{r['f1']:.2f}"
        table.add_row(
            rule_id,
            str(r["support"]),
            f"{pct(r['precision'], 0)} {interval(r['precision_ci95'], 0)}",
            f"{pct(r['recall'], 0)} {interval(r['recall_ci95'], 0)}",
            f1,
        )
    console.print(table)

    def show(name: str, rate: dict[str, Any]) -> str:
        return f"{name} {pct(rate['value'])} {interval(rate['ci95'])}"

    console.print(
        "  ".join(
            [
                show("critical miss", d["critical_miss_rate"]),
                show("false block (clean)", d["false_block_rate_clean"]),
                f"reviews/day {d['review_load_per_day']['reviews']}",
            ]
        )
    )


def _summary(sections: dict[str, Any], console: Console) -> None:
    inv = sections.get("invariants", {})
    perf = sections.get("performance", {})
    if inv:
        console.print(
            f"Invariants: {inv.get('passed')} passed, {inv.get('failed')} failed, "
            f"{inv.get('skipped')} scheduled"
        )
    if perf:
        lat, thr = perf["latency_one_core"], perf["throughput"]
        console.print(
            f"Latency per turn p99 {ms(lat['per_turn_ms']['p99'])}; "
            f"{thr['turns_per_s']:.0f} turns/s on {thr['workers']} workers"
        )
    ledger = sections.get("ledger")
    if ledger:
        console.print(f"Ledger: {ledger['entries']} entries, verified {ledger['verified']}")
    semantic = sections.get("semantic", {})
    if "ablation_test" in semantic:
        models = semantic["ablation_test"]["models"]
        chosen = semantic["ablation_test"]["selected"]
        console.print(
            f"Semantic: shipped {chosen}, test macro-F1 "
            f"{models[chosen]['test_macro_f1']:.3f} (vocabulary alone "
            f"{models['m0']['test_macro_f1']:.3f})"
        )
    alerts = [v for v, row in sections.get("drift", {}).get("versions", {}).items() if row["alert"]]
    console.print(f"Drift alerts: {', '.join(alerts) or 'none'}")
