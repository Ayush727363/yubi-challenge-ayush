# AUTOPILOT — unattended run from S6 to submission-ready

You are running **unattended overnight**. Ayush is asleep and will not answer questions or click
anything. Work through every stage below in order, fully, without stopping to ask.

## 0. Ground rules for this run (read once, obey always)

1. **CLAUDE.md is law** — especially §1 Integrity rules. No special-casing inputs, no weakened/skipped
   tests (except the two scheduled placeholders I9/I13 until P7/P8), no invented numbers, never read
   `data/blind/**`.
2. **Never ask questions.** When a decision is needed, pick the option most consistent with SPEC.md and
   the challenge rules, then log it in `docs/PLAN.md` under a `## Decisions (autopilot)` section:
   `- <time> <stage>: <decision> — <one-line reason>`. Only stop entirely if continuing would break
   CLAUDE.md §0/§1 — then write the reason at the top of PLAN.md and stop.
3. **Never `git push`**, never force anything, never delete outside the repo. Commit locally only.
4. **Per stage loop:** (a) re-read ONLY the SPEC sections named for that stage, (b) write a short plan
   (≤ 15 lines) into the Session Log, (c) implement test-first, (d) run the stage's exit checks,
   (e) fix until green, (f) tick PLAN.md boxes, (g) commit `"<stage>: <summary>"`.
5. **Token discipline — same quality, no waste:**
   - Don't re-read whole files you already know; read the section you need. Don't re-read SPEC.md fully.
   - Don't dump large outputs: use `pytest -q`, `--tb=short`, `| tail -40`, `head`.
   - Use `make test-fast` during work; full Docker `make test` / `make run` only at stage exit.
   - Don't regenerate data or retrain models unless the inputs changed.
   - No speculative refactors of finished stages; fix only what a failing check demands.
6. **Time-boxes are real.** If a stage exceeds its box by 50 %, apply the cut-line (PLAN.md), log it
   under Decisions, and move on. A finished, honest, smaller system beats an unfinished big one.
7. **Context:** when context gets heavy, `/compact` yourself is not available — instead finish the
   current sub-task, commit, and continue; rely on PLAN.md + git log as memory.
8. If a usage limit stops you, nothing is lost: everything is committed per stage. On resume,
   continue from the first unchecked PLAN.md item.

## 1. Quick verification of S1–S5 (≤ 20 min — do not redo work)

Run, in this order, and only read summaries:
```
git log --oneline -25
uv run pytest -q -m "not slow" --tb=line | tail -15
uv run pytest -q -m invariants --tb=line | tail -15
make run 2>&1 | tail -30
```
Check PLAN.md boxes P1–P4 against reality. Specifically confirm:
- `make run` works with `--network none`, no bind mounts, < 3 min; `uv.lock` + digest-pinned images.
- `callguard io validate` exists. `callguard audit` and `callguard guard` CLIs work.
- Every rule in SPEC §5.1 has a positive + hard-negative fixture with correct verdicts; rules have
  `scope: turn|call`.
- Invariant tests I1–I8, I10–I12, I14 pass; I9, I13 exist as scheduled skips.
- `.claude/settings.json` still denies `data/blind/**`; arch import test passes.
Fix anything missing or failing **first**, commit `"verify: s1-s5 gaps"`, log what you fixed, then go on.
If everything is fine, log "S1–S5 verified" and go on. Don't polish.

## 2. Stages

### S6 — Generator & splits (SPEC §10, §12 drift) · box 2.5 h
Seed grammars (YAML) with paraphrase families **A** and **B** (≥ 8 paraphrases per step per family;
English, Hinglish, romanized Hindi; B must use genuinely different sentence structures). Personas:
cooperative, angry, confused, hardship, third-party pickup, jailbreaker, "are you a bot?",
stop-calling, disputes amount. Records: realistic Indian lending data; call times incl. outside
08:00–19:00; dates before and after 2027-01-01; authorized_offers; 3 bot_versions with different
violation propensities. One mutator per rule + mandatory hard negatives per rule; noise layer
(punctuation/case loss, number words, fillers, homophones, code-switching, turn split/merge) with
correct label/turn remapping. Turn-level semantic labels (THREAT, SHAMING, ABUSIVE,
MISLEADING_CONSEQUENCE, INJECTION_COMPLIANCE, PRESSURE, NONE). Splits: train/dev = family A, test =
family B only, sample = 200 committed; manifest with seeds + sha256; `data/generated/` gitignored.
Generator must not import engine/detectors/semantic.
**Exit:** manifest shows family-disjoint test; label counts per rule per split printed into Session Log
(counts only); arch test green.

### S7 — Evaluation & report (SPEC §12) · box 2 h
Matching: turn-scope = (rule_id, turn_idx ± 1), call-scope = rule_id. Per-rule P/R/F1 + Wilson 95 % CI
+ support; call-level confusion; critical miss rate + Wilson upper bound; false-block rate on clean;
review load at 100k/day; latency percentiles with bootstrap CI; ECE/reliability (populated in S8);
drift per bot_version with alert (rate > baseline + 3σ).
CLI `callguard eval --split <train|dev|test|blind> --out <file.md|json>` (blind = aggregates only).
`run-all`: generate(test) → audit → eval test (+ blind if present) → invariants subset → short bench →
report.json + report.md + rich scorecard + environment block. Per-stage time budget.
**Also:** `make run INPUT=<path>` audits a user-supplied JSONL or plain-text file (docker cp in,
still `--network none`) and prints the scorecard (eval sections skipped when no labels). Add
`docs/INPUT_FORMAT.md` (schema + 2 tiny examples).
**Do NOT run blind eval yet** — run-all must skip blind until S12 (use a flag `--include-blind`,
default off until S12 flips it on).
**Exit:** `make run` < 3 min cold, scorecard prints, numbers come from real runs.

### S8 — Semantic tier (SPEC §11) · hard box 3.5 h
Hashing features (char 2–5 n-grams, 2^18 buckets, stable hash such as blake2b — never Python `hash()`),
shared by training and runtime. M1: sklearn LR (training group only) → `.npz` → numpy inference.
M2: all-MiniLM-L6-v2 ONNX + tokenizer.json via huggingface_hub, dynamic INT8 quantization with
onnxruntime.quantization, mean pooling + L2, LR head `.npz`. Input = agent turn + previous customer
turn. Isotonic calibration on dev (JSON). Thresholds on dev: review_threshold = flag ≤ 2 % of clean
calls; block_threshold = precision ≥ 0.95. Ablation M0/M1/M2/ensemble on test: per-class P/R/F1,
ECE, p99 latency. Un-skip I13 with a parity fixture. `models/semantic_v1/MANIFEST.json` (sha256,
source URL, Apache-2.0 licence, sizes); total < 60 MB, no file > 90 MB. Plug into semantic_class via
the existing plug-in point; degraded mode if models missing. Training seeded, < 10 min CPU.
Ship whatever wins on **dev**; say so plainly. If M2 isn't working at 3.5 h, ship M0+M1.
**Exit:** ablation in report; `make run` still < 3 min; no torch/sklearn at runtime (arch test).

### S9 — Concurrency, streaming, ledger, benchmark (SPEC §1, §13, §14) · box 2.5 h
Multiprocessing runner sharded by call_id (ONNX session per process, intra_op threads = 1),
deterministic output order. asyncio streaming simulator (N concurrent calls, accelerated pacing,
per-turn decision latency). SQLite WAL hash-chained ledger + `callguard ledger verify` + hourly
Merkle root in report. Bench: 1 vs N workers, calls/s, turns/s, p50/p95/p99 with CI, headroom vs
average / 3× peak / 10× stress. Extend I1/I11 to the real runner; implement I9 (byte flip, row
deletion, reorder all detected). If a SPEC §13 target is missed, profile once, fix reasonable
hotspots, report the remaining gap honestly.
**Exit:** `make bench` + `make run` numbers logged; all invariants green.

### S10 — API + WebSockets (SPEC §15) · box 1.5 h
FastAPI: POST /v1/audit (JSON or plain text), POST /v1/guard, GET /v1/calls/{id}, GET /v1/metrics,
GET /v1/policies, POST /v1/policies/validate, POST /v1/policies/shadow-diff (verdict transition
matrix + ≤ 20 masked examples on data/sample), POST /v1/policies/apply (hot reload → new sha),
GET /v1/healthz, WS /v1/stream?n=50&speed=… (per-turn events: call_id, turn, speaker, masked text,
running verdict, findings, latency_ms). Pydantic models; PII masked on every response; static files
from `src/callguard/api/static/`; `make demo` serves :8000. httpx tests for every endpoint incl.
422 on bad input and I8 no-PII-egress over API responses.
**Exit:** tests green; `make demo` starts; curl healthz + audit OK (then stop the server).

### S11 — Compliance Console UI (SPEC §15) · box 2.5 h
Vanilla HTML/CSS/JS ES modules, no build step, no CDN, no web fonts; split into `api.js` and
`views/*.js`. Build order: Transcript tester → Policy lab → Live wall → Metrics.
**Design brief — "CallGuard Console":** a telephone exchange crossed with an inspector's case file.
- The one bold element: **Live wall as a switchboard** — grid of call lines, each with a round status
  lamp (off/green/amber/red), line number, bot version, latest masked utterance as a one-line ticker;
  lamp glows briefly only when its state changes (respect prefers-reduced-motion).
- **Transcript = case file:** numbered turns in a left gutter, speaker column, text, and findings as
  margin notes aligned to the offending turn (rule id, severity, reason, citation); offending spans get
  a 2px underline in the verdict colour; hover links note ↔ span.
- Tokens (light theme): --paper #EDEFF2, --sheet #FFFFFF, --ink #1B2430, --ink-2 #5A6472,
  --rule #C9CED6, --pen #2B4C9B (links/buttons/focus), --pass #2F7D5B, --review #B97A00,
  --block #C2362F. Verdict colours only for verdict states.
- Type: headings/numerals "Bahnschrift", "DIN Alternate", "Roboto Condensed", system-ui; body
  "Segoe UI Variable Text", "Segoe UI", system-ui. Tabular numerals. Scale 13/15/18/24/32 px.
  Sentence case; no all-caps labels, no "→" in buttons, no "A · B · C" strings.
- Layout: left rail (Live wall, Transcript tester, Policy lab, Metrics) + top strip with policy
  version + short sha, model sha, ledger status. White panels, 1px --rule borders, radius 6px panels /
  4px controls, no shadows, no gradients.
- Live wall: controls (10/50/100 calls, speed, Start calls / Stop); counters (active, checked,
  blocked, in review, p99 ms); click a line → case-file side panel.
- Transcript tester: 5 prefilled examples (Hinglish wrong-rate call, split-PAN leak, clean call with
  authorised waiver, refused jailbreak, third-party pickup), textarea, collapsible record JSON,
  "Check call", optional "Dictate agent line" (Web Speech API, hidden if unsupported); verdict banner +
  risk score + case file.
- Policy lab: YAML editor with line numbers; "Validate" (errors with line numbers); "Preview impact"
  (3×3 old→new verdict matrix + examples); "Apply policy" with confirm → toast "Policy applied —
  version <sha>"; history of applied versions.
- Metrics: KPI row (critical miss rate + CI, false-block rate, review load/day, p99, throughput);
  per-rule P/R bars with CI whiskers; reliability diagram; latency histogram; drift per bot version with
  alert line — inline SVG.
- Copy: plain verbs; errors say what happened + how to fix; empty states invite action.
- Quality: 1280 px and 1024 px, stacks when narrow, visible 2px focus ring, WCAG AA contrast.
Verify with the Preview pane or headless screenshots if available; save one screenshot per view to
`docs/img/`. If screenshots aren't possible, log it and continue.
**Exit:** every view works against the real API; screenshots or a logged reason.

### S12 — Hardening + first-touch blind eval · box 2.5 h
1. **First touch, before any change:** flip blind on, run
   `uv run callguard eval --split blind --out docs/BLIND_RESULTS.md`, add the blind file's sha256, and
   commit `"s12: first-touch blind results"` immediately. Read only that aggregate file.
2. Analyse misses on the **test split only** (never open blind items): group FN/FP by rule and root
   cause; implement GENERAL fixes + adversarial and metamorphic tests per root cause.
3. Full `make test` in Docker; `bash scripts/timed_clean_run.sh` (< 150 s target).
4. Re-run eval: before/after on test; blind re-run labelled **post-hoc** in BLIND_RESULTS.md.
5. mypy/ruff clean on the strict packages.
**Exit:** all green, timing logged.

### S13 — Docs, compliance check, clean-room · box 2 h
1. README: `make run` first (+ raw docker commands), what the scorecard shows, mermaid architecture,
   execution flow, all commands, "Run on your own transcripts" (`make run INPUT=…`), screenshots,
   repo map.
2. docs/ARCHITECTURE.md (design + 10× scaling plan), docs/POLICIES.md (rule table with citations,
   severity, scope; state that RBI's directions don't mention AI and applying them is our
   interpretation).
3. SUBMISSION.md ≤ 800 words, exact 8 sections in order: 1 Problem Definition; 2 Solution Approach
   with usecase (step-by-step from the compliance officer's view + decision trade-offs and rationale);
   3 User Interface Design; 4 System Architecture & Technical Approach (formulation: verdict lattice
   and join, risk-score formula, fact tolerances, calibration, Wilson intervals; justify data
   structures/algorithms/runtime); 5 Invariants, Concurrency & Edge Conditions (incl. adversarial
   scenarios tested); 6 Empirical Benchmarks & Performance Metrics (incl. environment + baseline
   assumptions: turns/call, calling window, peak factor); 7 Trade-Off Analysis & Scalability Limits
   (10× bottlenecks + remediation); 8 AI Assistance Audit Log (all tools + ≥ 1 real code-level entry
   from docs/AI_AUDIT_LOG.md). Header: Problem 4 – AI Voice Agent Safety & Invariant Verification;
   placeholders <NAME>, <ROLL>, <REPO_URL>, <SHA>. Every number from the latest report.json (state run
   id). Add tests/docs/test_submission.py (≤ 800 words, headings in order, numbers traceable) and run it.
4. docs/DEFENSE_PREP.md: 25 likely questions with crisp answers grounded in this repo (why not
   LLM-as-judge, FP vs FN, 10× scaling, determinism, rules + classifier, blind-set honesty, invariant
   tests vs proofs), 5 live "change the constraint" twists with the exact YAML/code change each, honest
   known limitations.
5. Compliance table (print + save to docs/COMPLIANCE.md): repo structure; mandates 1–5 (one command
   < 3 min with timing.json; pinning; invariant suites; generalization evidence; freeze plan C1/C2);
   pillars 35/25/20/20. Fix any gap found.
6. Clean-room: `git clone` the repo into a temp folder outside the project, `make run` there, log the
   seconds, delete the temp folder.
Commit `"s13: docs and submission"`. **Do not push.**

### S14 — Only if time remains: UI polish
Critique each view against the S11 brief (hierarchy, spacing, alignment, contrast, empty/error states,
focus, 1024 px). Make at most 8 improvements without changing APIs or tests. Update screenshots. Commit.

## 3. Finish line
Write a **Morning summary** at the top of `docs/PLAN.md`: stages done, key metrics (from report.json),
time of last `make run`, anything cut or decided (link to Decisions), and the exact next steps for
Ayush (fill name/roll, C1/C2 commits, push, submit before 16:30 Sunday). Then stop.
