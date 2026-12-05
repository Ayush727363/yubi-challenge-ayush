# Compliance with the challenge rules

Checked on Sat 5 Dec 2026 against the reference run 20261205T075934Z (commit a06b92a). Every "yes" names the
evidence. Gaps are stated, not hidden.

## Required repository structure

| Item | Status | Evidence |
|---|---|---|
| `README.md` | yes | one-command run first, scorecard, architecture, commands, own transcripts, screenshots, repo map |
| `SUBMISSION.md` | yes | 8 sections in order, ≤ 800 words; `tests/docs/test_submission.py` checks both and number traceability |
| `Dockerfile` | yes | base images pinned by `@sha256` digest; non-root user; offline run |
| Pinned lockfile | yes | `uv.lock`; `uv sync --frozen` in the image; `make lint` runs `uv lock --check` |
| `src/` | yes | `src/callguard/` |
| `tests/` with unit, edge-case and invariant tests | yes | 2,019 tests: `unit/`, `adversarial/` and `metamorphic/` (edge cases), `invariants/` (I1–I14), `integration/`, `arch/`, `docs/` |

## Mandates

| Mandate | Status | Evidence |
|---|---|---|
| 1. One command builds and runs end to end in < 3 minutes | yes on this machine with packages cached; **at risk on a slow network** | `make run`: run 25 s; `docker build --no-cache` + run 110 s (`docs/results/timing.json`). The cold run of P1 took 395 s, almost all of it downloading packages at about 0.4 MB/s. `CONFIRM=yes make timed-clean-run` writes `reports/timing.json` for a truly cold run; run it on the network the graders use |
| 2. Strict dependency pinning | yes | exact versions in `pyproject.toml`, hashes in `uv.lock`, `--frozen`, digest-pinned images, `uv_build` pinned |
| 3. Invariant suites | yes | 14 invariants, 140 tests, all passing in `make run`; each mutation-checked (PLAN Session Log); no skipped tests (`tests/arch/test_no_skips.py`) |
| 4. Generalisation evidence (no hardcoding, out-of-sample) | yes | test split uses only unseen phrasings (family B); blind set by other authors, first touch recorded before any change (`docs/BLIND_RESULTS.md`); generator independent of detectors (architecture test) |
| 5. Freeze plan C1/C2 | prepared, not executed | PLAN P11: C1 = everything final, C2 = only the SHA line; Ayush records the SHA and submits |

## Pillars

| Pillar (weight) | Where it is shown |
|---|---|
| Correctness & invariants (35 %) | per-rule precision/recall with Wilson intervals on test and blind; 14 invariants; fixtures with a positive and a hard negative per rule |
| Engineering rigor (25 %) | pinned, offline, deterministic; strict mypy and ruff; fail-closed degraded mode; hash-chained ledger; 28 logged AI mistakes with their guards |
| Performance & quantitative depth (20 %) | p99 1.41 ms per turn; 8,359 turns/s on 8 workers (6.2× the 10× load); live simulation; calibration and ablation; drift alert |
| Live defense (20 %) | `docs/DEFENSE_PREP.md`: 25 questions, 5 live rule changes with the exact YAML, known limitations |

## Integrity rules (CLAUDE.md §1)

| Rule | Status |
|---|---|
| No special-casing of test inputs, ids or fixtures in `src/` | kept; S12 fixes are vocabulary and patterns for kinds of conduct, each with a look-alike test |
| No weakened or skipped tests | kept; four tests were re-anchored to the calibrated thresholds (same three regions asserted), logged under Decisions |
| Generator does not import engine, detectors or semantic | enforced by `tests/arch/test_imports.py` |
| Blind set never opened | kept; only `callguard eval --split blind` read it; only aggregates were looked at |
| No invented numbers | every number in SUBMISSION is checked against the committed snapshot of the reference run |
| Real audit-log entries | AIA-1 to AIA-28 in `docs/AI_AUDIT_LOG.md` |
