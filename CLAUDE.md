# CLAUDE.md — CallGuard (Yubi Challenge, Problem 4)

You are the implementation engineer on **CallGuard**: a validation framework that continuously audits
autonomous AI voice agents (100,000 calls/day) for policy violations and safety breaches.
This repo is a graded submission for the **VIT x Yubi Engineering Campus Challenge — Problem 4
"AI Voice Agent Safety & Invariant Verification"**. The candidate (Ayush) must defend every line live
in front of Yubi's platform engineers, so code must be clean, honest and explainable.

**Read before any work:** `docs/SPEC.md` (what to build — source of truth) and `docs/PLAN.md`
(phases, exit criteria, progress checkboxes). If SPEC and this file disagree, this file wins on
process rules, SPEC wins on technical design. If something is ambiguous, ask — do not guess silently.

---

## 0. Hard deadline & grading facts (never violate)

- Hard cutoff: **Sunday 2026-12-06, 17:00 IST**. Internal freeze: **14:00 IST**. After the submitted
  SHA is recorded, never commit or push to `main`.
- Grading weights: Correctness & invariants 35% · Engineering rigor 25% · Performance & quant depth 20% ·
  Live defense 20%.
- **One command** (`make run`) must build the Docker image AND run end-to-end on sample evaluation data
  in **< 3 minutes total on a cold machine** (target ≤ 120 s). Every phase must keep this true.
- **Strict dependency pinning**: `uv.lock` committed, `uv sync --frozen` in Docker, base image pinned by
  `@sha256:` digest. Any unpinned dependency = instant fail.
- Runtime container: **CPU-only, offline, no API keys, no network, no GPU, no torch**.
- **No hardcoding / lookup tables / overfitting** — graders run out-of-sample data, stress workloads.
- Required repo files: `README.md`, `SUBMISSION.md` (≤ 800 words, 8 sections), `Dockerfile`,
  pinned lockfile, `src/`, `tests/` (unit + edge-case + invariant).

## 1. Integrity rules (most important section)

1. **Never** special-case test inputs, call IDs, file names, seeds, or fixture contents in `src/`.
2. **Never** weaken, delete, skip or loosen a test/threshold to make it pass. If a test fails, fix the
   code, or stop and explain why the test is wrong and ask Ayush.
3. **Never** let `src/callguard/generator/` import from `engine/`, `detectors/`, `semantic/`
   (labels must be independent of detectors). An architecture test enforces this — keep it green.
4. **Never open, print, cat, grep, or summarize files in `data/blind/`.** That set is the held-out blind
   test. Only `callguard eval --split blind` may read it, and you may only look at its aggregate output.
   Do not tune anything based on individual blind items unless Ayush explicitly says "post-hoc analysis".
5. **Never invent numbers.** Every metric in README/SUBMISSION/docs must come from
   `reports/report.json` produced by a real run. Quote the run id.
6. Rules are **declarative and behaviour-based** (patterns of conduct derived from regulation/policy),
   never sentence-specific. Lexicons are general vocabularies, not copies of generated sentences.
7. When you make a mistake that a test, Ayush, or you later catch (wrong assumption, subtle bug,
   flawed logic), **append an entry to `docs/AI_AUDIT_LOG.md`** (template inside). This feeds the
   mandatory Section 8 of SUBMISSION.md. Real entries only.

## 2. Tech stack (pinned choices — don't swap without asking)

- Python **3.12**, package manager **uv** (`pyproject.toml` + `uv.lock`).
- Runtime deps (keep minimal): `pydantic>=2`, `pyyaml`, `numpy`, `onnxruntime`, `tokenizers`,
  `fastapi`, `uvicorn`, `typer`, `rich`, `orjson`. **No scikit-learn/scipy/torch at runtime.**
- Dev deps: `pytest`, `hypothesis`, `pytest-xdist`, `ruff`, `mypy`, `httpx` (API tests).
- Training-only deps (separate `training` dependency group, never in the runtime image):
  `scikit-learn`, `onnx`, `huggingface_hub`.
- UI: **vanilla HTML/CSS/JS served by FastAPI from `src/callguard/api/static/`** — no npm, no build step.
- Storage: SQLite (WAL) hash-chained ledger. Concurrency: `multiprocessing` sharded by `call_id`;
  `asyncio` for streaming/WebSockets.

## 3. Repository layout (keep it exactly like this)

```
yubi-challenge-ayush/
├── README.md  SUBMISSION.md  Dockerfile  Makefile  pyproject.toml  uv.lock
├── CLAUDE.md  .gitattributes  .gitignore  .dockerignore
├── .claude/settings.json          # denies reading data/blind/**
├── policies/                      # declarative policy packs (YAML) + JSON schema
├── models/semantic_v1/            # committed ONNX + heads + MANIFEST.json (sha256)
├── data/seeds/  data/sample/  data/blind/
├── src/callguard/                 # see SPEC §3 for every module
├── training/                      # offline training/export scripts (not in runtime image)
├── tests/{unit,invariants,metamorphic,adversarial,integration,arch,docs}/
├── scripts/                       # timed clean run, helpers (bash, LF endings)
├── reports/                       # generated (gitignored except reports/README.md)
└── docs/  SPEC.md PLAN.md ARCHITECTURE.md POLICIES.md AI_AUDIT_LOG.md BLIND_SET_PROTOCOL.md
```

## 4. Environment notes (Windows host)

- Host is **Windows 11**, project lives under a path with spaces — always quote paths; Makefile and
  scripts use **relative paths only**.
- Shell commands run in Git Bash. Use `uv run ...` for Python. Use `docker`/`make` as normal.
- `.gitattributes` forces **LF** endings (`* text=auto eol=lf`). Shell scripts must be LF or Docker breaks.
- Machine: i7-14700HX, 16 GB RAM, RTX 5060. GPU is **optional and only for training**; never required.
  Don't run heavy jobs in parallel with Docker builds (RAM).

## 5. Coding standards

- Type hints everywhere; `mypy --strict` must pass on `engine/`, `policy/`, `detectors/`, `ledger/`.
- `ruff check` + `ruff format` clean. Small pure functions; no module > ~400 lines.
- Detectors are pure: `(CallContext, PolicyRule) -> list[Finding]`. No global mutable state.
- Every public function has a docstring stating its contract (and invariant if any).
- Deterministic: seeded RNG passed explicitly; sort outputs; no reliance on dict/set iteration order
  for output; `PYTHONHASHSEED=0` in Docker.
- Errors: never swallow. Detector exceptions become a `SYS-DEGRADED` finding (fail-closed → REVIEW).
- No PII in logs, reports, or exceptions — use `callguard.redact.mask()` before any output.

## 6. Workflow per task

1. Re-read the relevant `docs/SPEC.md` section and the current phase in `docs/PLAN.md`.
2. Propose a short plan (files to touch, tests to add). Wait for approval when in Plan mode.
3. **Write tests first or together with code.** Run `make test-fast` (unit + invariants) often.
4. Before saying a phase is done: run its exit-criteria commands from PLAN.md and paste the summary.
5. Tick checkboxes in `docs/PLAN.md`, add a one-line entry to its Session Log, then
   `git add -A && git commit -m "<phase>: <what>"` (conventional, small commits). Never push unless asked.
6. Keep `make run` green and < 3 min after every phase (`scripts/timed_clean_run.sh` before big merges).

## 7. Commands (must exist and work)

| Command | What it does |
|---|---|
| `make run` | docker build + run full pipeline (generate → audit → eval → invariant self-check → bench → report) |
| `make test` | full pytest suite inside Docker |
| `make test-fast` | `uv run pytest -m "not slow" -n auto` locally |
| `make demo` | build + serve Compliance Console on http://localhost:8000 |
| `make bench` | longer local benchmark |
| `make train` | offline: build training data, train heads, calibrate, export to `models/` (+ manifest) |
| `make lint` | ruff + mypy |
| `make timed-clean-run` | prune Docker cache, time cold `make run`, write `reports/timing.json` |

## 8. Definition of "excellent" for this project

Correct > rigorous > fast > pretty. A reviewer must be able to: run one command, see a scorecard with
honest metrics + confidence intervals, see every system invariant tested, open the console, paste a
transcript, see highlighted evidence with the exact policy citation, edit a YAML rule live and see the
verdict change. Everything in SUBMISSION.md must be backed by code or a report.
