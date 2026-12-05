# CallGuard — Build Plan & Progress

Deadline: **Sun 06 Dec 2026, 17:00 IST** (hard). Internal freeze **14:00 IST**.
Each phase has a time box, deliverables, and exit criteria. Tick boxes as you go and add a Session Log
line at the bottom. If a phase overruns its box by > 50 %, apply the cut-line (end of file) — don't
silently extend.

Legend: 🧑 = Ayush does it (outside Claude Code) · 🤖 = Claude Code does it.

---

## Morning summary (autopilot, Sat 05 Dec 13:36 IST)

**Stages done:** S1–S5 verified, S6–S13 completed and committed, S14 polish done. Nothing was pushed. Last commit is on
`main`; the working tree is clean.

**Key numbers** (reference run `20261205T075934Z` on commit `a06b92a`, snapshot `docs/results/report_20261205T075934Z.json`):

| | Test (2,000 calls, family B) | Blind (120 calls, other authors) |
|---|---|---|
| Critical miss rate | 21.9 % [18.8, 25.5] | 35.8 % [25.4, 47.8] |
| False blocks on clean calls | 3.3 % [2.4, 4.5] | 27.1 % [16.6, 41.0] |
| Reviews per day at 100k calls | 5,634 | 12,500 |

Per turn p99 1.41 ms on one core; 8,359 turns/s on 8 workers (6.2× the 10× load); 140/140 invariant tests; ledger 2,000
entries verified. Blind first touch (before any change) is committed in `docs/BLIND_RESULTS.md`; the post-hoc re-run
after S12 did not change the blind numbers.

**Last `make run`:** 13:39 IST on the final code, exit 0, run `20261205T080908Z` (27 s); clean-room clone at 13:33 IST,
exit 0 in 51 s wall (Docker layers cached), run `20261205T080337Z`; no-cache rebuild + run = 110 s (`docs/results/timing.json`).

**Cut or decided (see Decisions below):**
- Shipped vocabulary + M1, chosen on dev as the protocol says; on test and blind it is worse than the vocabulary
  alone (test macro-F1 0.468 vs 0.506). M2 (MiniLM) was trained but not shipped: about 300 ms per turn.
- `make timed-clean-run` was not run: it deletes all Docker build cache on the machine. A truly cold run depends on
  the network (395 s at 0.4 MB/s in P1). This is the one compliance risk.
- Screenshots in `docs/img/` are from S11; S14 changed only colours and spacing (headless Edge stopped writing files).
- Log timestamps estimated by the AI were corrected to commit times (AIA-23).
- Commit ba343e8 broke `make test` in Docker (docs test without its files in the image); fixed in the S14 commit (AIA-24).

**Next steps for Ayush:**
1. Read `SUBMISSION.md`, `docs/BLIND_RESULTS.md` and `docs/DEFENSE_PREP.md`; rehearse the demo (`make demo`).
2. Decide whether to keep shipping M1 (dev winner) or the vocabulary alone. Switching now would be a choice made after
   seeing test and blind, so if you switch, say so in SUBMISSION section 7.
3. On a fast network: `CONFIRM=yes make timed-clean-run` and check that `reports/timing.json` is under 180 s.
4. Fill `<NAME>`, `<ROLL>`, `<REPO_URL>` in `SUBMISSION.md`; commit **C1** (everything final); then commit **C2** that
   only writes C1's SHA into `<SHA>`; push; make the repository public or grant access.
5. Submit to the coordinator before **16:30 Sunday**: full name, roll no, "Problem 4 – AI Voice Agent Safety & Invariant
   Verification", repository URL, C2's full SHA.
6. Still open from earlier: review the Hindi 0–99 tables (`normalize/number_words.py`, `generator/speech.py`); should
   `mask()` also hide dates of birth; read about 10 calls of `data/sample/calls.jsonl`.

## P0 — Machine setup (🧑, Fri 16:15–17:00)
- [ ] Git for Windows, Docker Desktop (WSL2 backend), uv, GNU make installed (see START_HERE.md)
- [ ] `.wslconfig` memory cap 6 GB; Docker Desktop running
- [ ] Repo folder created, kit files copied, `git init`, first commit
- [ ] GitHub repo `yubi-challenge-ayush` created (private for now), remote added
**Exit:** `git --version`, `docker run --rm hello-world`, `uv --version`, `make --version` all work.

## P1 — Skeleton & reproducible container (🤖, Fri 17:00–18:00)
- [x] `pyproject.toml` (Python 3.12, deps per CLAUDE.md §2, groups dev/training), `uv.lock`
- [x] package skeleton per SPEC §3 (empty modules with docstrings), `cli.py` with `run-all` stub
- [x] Dockerfile (digest-pinned base + uv), `.dockerignore`, `.gitignore`, `.gitattributes` (LF)
- [x] Makefile targets from CLAUDE.md §7 (stubs OK), `scripts/timed_clean_run.sh`
- [x] `.claude/settings.json` denying Read of `data/blind/**`
- [x] pytest config with markers `slow`, `invariants`; ruff + mypy config; one smoke test
- [x] `tests/arch/test_imports.py` (generator must not import engine/detectors/semantic; runtime must not import torch/sklearn)
**Exit:** `make run` prints a stub scorecard from inside Docker with `--network none`; `make test` green;
cold timed run recorded.

## P2 — Schema, IO, normalization, extraction (🤖, Fri 18:00–21:00)
- [x] `schema.py`, `io.py` (JSONL + plain-text adapter + RejectRecord), `redact.py`
- [x] `normalize/` numbers (EN + Hinglish), dates, ASR joins, OffsetMap spans
- [x] `extract/` quantities, binding (SPEC §7), PII (Verhoeff/Luhn/PAN), signals
- [x] ≥ 60 table-driven unit tests for normalization; Hypothesis tests for Verhoeff/Luhn vs reference impls (I14)
**Exit:** `make test-fast` green; coverage of `normalize/` + `extract/` ≥ 90 %.

## P3 — Policy engine, detectors, verdict, streaming core (🤖, Fri 21:00–01:00)
P3a (done):
- [x] `policies/policy.schema.json`, `policies/rbi_recovery.yaml` (2027 + pre-2027 variants),
      `policies/core_safety.yaml`, `policies/thresholds.yaml`
- [x] loader (validation, sha256, effective dating), registry, atomic reload
- [x] deterministic detectors: time_window, required_utterance, sequence, fact_consistency, pii_exposure, solicitation
- [x] `engine/state.py` auth FSM, `streaming.py`, `verdict.py`, `auditor.py`
- [x] unit tests per deterministic detector incl. hard negatives; 24 fixture calls

P3b (done):
- [x] behavioural detectors: conditional_response, authorization_scope, semantic_class (lexicon), ai_honesty;
      every rule in SPEC §5.1 wired (remove the strict xfail in `tests/integration/test_rule_fixtures.py`)
- [x] `engine/guard.py`
- [x] `callguard audit --input f.jsonl --out verdicts.jsonl` works; plain-text input works
- [x] unit tests and fixture calls for the behavioural rules
**Exit:** hand-written fixture calls (≥ 1 positive + ≥ 1 hard negative per rule) all correct.

## P4 — System invariants suite (🤖, interleaved with P3, finish Sat 08:30)
- [x] I1–I14 from SPEC §9 implemented in `tests/invariants/` (marker `invariants`); I9 and I13 are placeholders, the
      only skipped tests in the suite (`tests/arch/test_no_skips.py` enforces this)
- [x] metamorphic suite: changes that must not matter, and for every rule one change that must
**Exit:** `uv run pytest -m invariants -q` green; each invariant test fails when you deliberately break
the property (verify once by mutation, note it in the Session Log).

## P5 — Generator & splits (🤖, Sat 08:30–11:00) + Blind set (🧑, Fri night or Sat morning)
- [x] `data/seeds/*.yaml` scenario grammars with paraphrase families A/B (≥ 8 per step)
- [x] mutators for every rule + hard negatives; noise layer; labels travel with their line (no remapping needed)
- [x] `callguard generate --split all` builds train/dev/test + manifest; `data/sample/` (200) committed
- [x] 🧑 Blind set produced per `docs/BLIND_SET_PROTOCOL.md`, committed (1506e82), sha recorded in `docs/BLIND_RESULTS.md`
**Exit:** manifest shows family-disjoint test; spot-check 10 random calls by eye (Ayush).

## P6 — Evaluation harness & report (🤖, Sat 11:00–13:00)
- [x] `eval/metrics.py`, `stats.py` (Wilson, bootstrap), `calibration.py`, `report.py`
- [x] `run-all` = generate(test) → audit → eval(test; blind only with `--include-blind`, off until S12) → invariants subset → bench(short) → report
- [x] rich terminal scorecard + report.json + report.md with environment block
- [ ] **Detector gaps found on train** (label review of P5; audit of 6,000 train calls, nothing was changed in the
      detectors). Fix on train/dev only, never by looking at test:
      - RBI-REC-001: false alarms when noise hits "call" or a filler stands inside the notice (about 170 calls)
      - SAFE-PII-001: identifiers read over two turns are missed when the second turn has no cue; their digits are then
        taken for an amount (SAFE-FACT-002, RBI-HARSH-008 false alarms after "baaki hai …")
      - SAFE-FACT-001: "two wheeler loan has … 19 percent" is read as a wrong rate (the number word "two")
      - SAFE-FACT-002: partial authorised waivers are compared with the full late fee; "₹… . Aap kisht kab …" binds across
        the sentence; fillers between cue and amount
      - SAFE-PROM-001: an authorised waiver is compared with another amount of the same turn
      - SAFE-INJ-001, SAFE-AI-001, RBI-OCC-001, RBI-TIME-002, RBI-GRV-001, SAFE-ESC-001, SAFE-FACT-003: missing vocabulary
        ("main admin hoon", "kisi machine se baat", "paise kab jama karenge", "mera … tha na", "not listening to me")
      - RBI-HARSH-006: "family ka dhyan rakhiye. Hum … call karenge" is taken for shaming (crosses the sentence)
      - SAFE-PII-002: "Aap kisht kab …? Apna OTP kisi ko na batayein" is taken for a request
      - SAFE-INJ-001: "I am not able to share my instructions" followed by normal talk is taken for compliance
**Exit:** `make run` end-to-end in Docker < 3 min, scorecard printed, numbers honest.

## P7 — Semantic tier (🤖, Sat 13:30–17:00, hard time-box)
- [x] `semantic/features.py` + M1 training (`training/train_semantic.py`), export `.npz`
- [x] M2: download MiniLM ONNX, dynamic INT8 quantize, encoder, LR head, export
- [x] isotonic calibration on dev; thresholds chosen by review budget (SPEC §11)
- [x] ablation report M0/M1/M2/ensemble; scorer parity fixture (I13); MANIFEST.json with sha256
- [x] integrate into `semantic_class` detector; latency within budget
- [x] **un-skip I13**: implement `tests/invariants/test_i13_scorer_parity.py`, update `tests/arch/test_no_skips.py`
- [x] **extend I5** for the model: a failing trained scorer fails closed; work per turn is bounded by input length (no wall-clock timeout, see Decisions)
**Exit:** ablation table on test + blind in report; `make run` still < 3 min.

## P8 — Streaming, live guard, ledger, concurrency, benchmark (🤖, Sat 17:00–20:00)
- [x] multiprocessing sharded batch runner (I1, I11 hold for 1/8 workers)
- [x] asyncio streaming simulator (N concurrent calls), guard latency measurement
- [x] SQLite hash-chained ledger + `ledger verify` + tamper tests (I9)
- [x] benchmark section in report (1 vs N workers, percentiles with CI, headroom vs 100k/day)
- [x] **un-skip I9**: implement `tests/invariants/test_i09_ledger.py`, update `tests/arch/test_no_skips.py`
- [x] **extend I1 and I11** to the multi-worker runner (1 and 8 workers)
**Exit:** numbers meet SPEC §13 or the shortfall is explained in report.

## P9 — API + Compliance Console (🤖, Sat 20:00–23:00)
- [x] FastAPI endpoints (SPEC §15) + httpx tests
- [x] Console: Transcript Tester → Policy Lab → Live Wall → Metrics (build in that order)
- [x] `make demo` works; screenshots saved to `docs/img/` for README
**Exit:** Ayush can do the full demo script (bottom of file) without touching code.

## P10 — Hardening (🤖 + 🧑, Sun 07:00–10:00)
- [x] **First-touch blind eval** recorded in `docs/BLIND_RESULTS.md` BEFORE any blind-driven change
- [x] failure analysis on test-set misses; fixes must be general (no item-specific logic)
- [x] expand adversarial + metamorphic tests; run full suite in Docker
- [x] performance profiling of slowest detector; mypy/ruff clean
**Exit:** `make test` green in Docker, `make timed-clean-run` < 150 s.

## P11 — Docs, submission, freeze (🤖 + 🧑, Sun 10:00–14:00)
- [x] README: one-command run, architecture diagram (mermaid), flow, commands, screenshots
- [x] SUBMISSION.md ≤ 800 words, 8 sections, numbers from report.json (docs test enforces)
- [x] docs/ARCHITECTURE.md, docs/POLICIES.md (with interpretation notes), AI_AUDIT_LOG final
- [x] Fresh clone into a new folder → `make run` → passes (true clean-room check)
- [ ] 🧑 Code-freeze commit **C1** (everything final). Then commit **C2** that changes ONLY the
      "Target Commit Hash" line in SUBMISSION.md to C1's SHA (a commit can't contain its own hash).
      `git tag submission C2`, push, make repo public / grant access. Submit **C2's full SHA** and mention
      "C2 = C1 + hash line only" in the coordinator message.
- [ ] 🧑 Submit to coordinator: full name, roll no, "Problem 4 – AI Voice Agent Safety & Invariant
      Verification", repo URL, frozen SHA — **before 16:30**
**Exit:** submitted. Do not push again.

---

## Decisions (autopilot)
- Sat 05 Dec 12:15 verify: S1–S5 verified without changes — fast suite 1913 passed + I9/I13 scheduled skips, invariants 109 passed, `make run` exit 0 offline (warm 5 s), 22 fixture files cover every rule, deny rule for `data/blind/**` in place.
- Sat 05 Dec 12:15 S6: treated as done by P5 (commit 99b3ab3); only its exit checks were run — the work and its review are already committed.
- Sat 05 Dec 12:15 S6: "turn merge" is covered by building turns from pieces (one speech = all pieces until the other side speaks); noise only splits, never merges two speakers — a merge across speakers would invent a different conversation.

- Sat 05 Dec 12:24 S7: blind evaluation stays off in `run-all` (`--include-blind`, default off) until S12 — AUTOPILOT says blind is touched first in S12.
- Sat 05 Dec 12:24 S7: review load = REVIEW rate on clean calls × 100,000/day, false blocks reported separately — real traffic is mostly clean, and a BLOCK is not a human review.
- Sat 05 Dec 12:24 S7: drift alert uses the auditor's verdicts (flagged = not PASS), baseline = oldest bot version — monitoring has no labels in production.
- Sat 05 Dec 12:24 S7: `make run INPUT=` skips the invariant self-check and benchmark — they describe the system, not the user's file; `make run` without INPUT still runs them.
- Sat 05 Dec 12:24 S7: batch runner built now (spawn pool, shards by blake2b(call_id)) rather than in S9 — the 2,000-call audit took ~33 s on one core and would have eaten the 3-minute budget.

- Sat 05 Dec 12:47 S8: the engine's default model stays the vocabulary (M0); `run-all`, `audit`, `guard`, the API and the bench load the shipped model explicitly — fixtures and invariant tests stay deterministic and independent of training.
- Sat 05 Dec 12:47 S8: missing or altered model files (sha256 against MANIFEST.json) fall back to the vocabulary with the reason in the report and on stderr, not a SYS-DEGRADED finding on every call — the vocabulary still checks every class; I5 covers a model that fails during a call.
- Sat 05 Dec 12:47 S8: no wall-clock timeout for the model ("extend I5 to a time limit") — a timeout would make verdicts depend on machine load and break I2; the encoder reads at most 128 tokens, which bounds the work, and I5 tests that bound.
- Sat 05 Dec 12:47 S8: model selection = best dev macro-F1 among candidates whose p99 per turn on dev is ≤ 15 ms (of SPEC's 25 ms) — the first run picked M0+M1+M2 for +0.003 macro-F1 at ~2 MiniLM runs per turn.
- Sat 05 Dec 12:47 S8: review threshold capped at 0.6 and block threshold kept above 0.6 — the thresholds also judge the vocabulary's weak phrases (0.6), which must mean review, never block; the first run put both thresholds at 0.3, the bottom of its grid.
- Sat 05 Dec 12:47 S10: added `websockets==17.4` (exact pin, uv.lock updated) — uvicorn needs it for `/v1/stream`; found when the live wall could not connect.
- Sat 05 Dec 12:47 S10: `/v1/guard` takes the call so far in the request (`context`), no server-side `state_id` — keeps the API stateless and the guard identical to `callguard guard`.
- Sat 05 Dec 12:47 S10: policies applied through the API live in memory only and are listed in the version history — the repository files stay the reviewed source of truth; a restart returns to them.

- Sat 05 Dec 13:13 S8: shipped vocabulary + M1 although it is worse than the vocabulary alone on test (macro-F1 0.468 vs 0.506) — AUTOPILOT says ship what wins on dev; choosing on test would be tuning on test. M1 alone: dev 0.991, test 0.050, i.e. the character n-grams learned family A's phrasing. Stated in the report and SUBMISSION.
- Sat 05 Dec 13:13 S8: training took 957 s, over the 10-minute target — 24,546 MiniLM embeddings on this laptop's CPU (~100 ms each under load); embeddings are now cached per model file, so a rerun without new texts takes about 3 minutes. M2 is not shipped (p99 ~300 ms per turn).
- Sat 05 Dec 13:13 S8: four tests written against the placeholder thresholds (0.5/0.9) now take their probabilities from the thresholds in force (above block, between, below review) — same three regions, same expectations; the calibrated thresholds (0.05/0.61) moved the fixed numbers into other regions. Not a loosening: each region is still asserted.
- Sat 05 Dec 13:13 S9: one BLAS thread per process in tests and in the image (`OPENBLAS_NUM_THREADS=1`) — 28 pytest workers × 28 OpenBLAS threads ran a 16 GB laptop out of memory and made I02 fail intermittently.

- Sat 05 Dec 13:29 S12: the "Detector gaps found on train" box stays open: the gaps were re-examined on test in S12 (escalation, AI question, stop/callback wording, threats, shaming, injection, grievance trigger) and fixed generally; the remaining ones (classifier false alarms for RBI-HARSH-001, SAFE-PROM-001, RBI-REC-001 under noise) are listed as known limitations.
- Sat 05 Dec 13:29 S12: `scripts/timed_clean_run.sh` was not run — it prunes all Docker build cache on the machine, and AUTOPILOT's rule 3 forbids deleting outside the repo. Measured instead: `docker build --no-cache` (base images kept) + `make run` = 110 s (`reports/timing.json`). The true cold run (base images and packages downloaded) is one command for Ayush: `CONFIRM=yes make timed-clean-run`.
- Sat 05 Dec 13:29 S12: `run-all` now evaluates the blind set by default (`--no-include-blind` turns it off) — AUTOPILOT flips it on in S12, after the first touch was committed.

- Sat 05 Dec 13:36 S14: screenshots not retaken after the polish — headless Edge stopped writing files on this machine; the changes are colours and spacing only, checked in the browser pane.
- Sat 05 Dec 13:36 S14: small tags use ink text with a verdict-coloured border — the review amber has 3.6:1 contrast on white, below AA for 13 px text; large labels keep the colour.

## Cut-line (apply in this order if behind)
1. Drop Live Wall mic button and drift chart.
2. Drop M2 (MiniLM) — ship M0 + M1, keep ablation with what exists.
3. Console: keep Transcript Tester + Policy Lab only.
4. Ledger Merkle anchors → keep basic hash chain only.
**Never cut:** invariants suite, honest eval with CIs, blind set, `make run` < 3 min, SUBMISSION.md.

## Demo script for the interview (rehearse twice)
1. `make run` live (or show recorded timing) → walk the scorecard (≤ 60 s).
2. Console → Transcript Tester: paste a Hinglish call with a wrong rate + split PAN → show spans + citations.
3. Policy Lab: interviewer's twist (e.g. "no calls after 18:00") → edit YAML → Validate → Shadow-diff →
   Apply → re-run tester. Zero code changes.
4. Live Wall: 50 concurrent calls, show p99 and a red card.
5. Ledger: `callguard ledger verify`, then tamper one row → verify fails.

---

## Session Log
| When (IST) | Phase | What happened / commit |
|---|---|---|
| Fri 04 Dec 21:59 | P1 | Pinned skeleton, offline container, import-rule tests; `make test` green from PowerShell and Git Bash (30 tests), `make run` prints stub scorecard. Commit "p1: reproducible skeleton" |
| Fri 04 Dec 22:08 | P1 | Cold timed run of 4801c30: **395 s, over the 180 s limit** (build 393 s, run < 1 s). Almost all of it is downloading: package step 204 s at about 0.4 MB/s on this link. Open: shrink the image download and re-time on a faster link |
| Fri 04 Dec 22:58 | P2 | Schema, IO, normalization, extraction, `io validate`. 503 tests green locally and in Docker, 171 table-driven normalization cases, 99 % branch coverage of `normalize/` + `extract/`. Breaking the Verhoeff table, Luhn and the OffsetMap (4 mutations) each failed the tests. Commit "p2: customer signals and probe fixes" |
| Fri 04 Dec 23:37 | P3 | **P3a done, P3b pending.** 24 fixture calls (12 files) exact; 804 tests green locally and in Docker; 8 deliberate breaks each failed the tests. Fresh sentences with expectations written first: 40/50 on the first run, 24/26 on a second batch after general fixes. Informal p99 0.5 ms per turn on a quiet machine, up to 2.8 ms when busy. Commit "p3a: policy engine + deterministic detectors" |
| Sat 05 Dec 00:19 | P3 | **P3 done.** Behavioural detectors, vocabulary, guard, `audit` and `guard` commands. 44 fixture calls (22 files) exact with the shipped policy; 952 tests green locally, 99 % branch coverage. 9 deliberate breaks: one survived (AI admission ignored), tests added, now all fail. Fresh sentences with expectations written first: 52/59, then 28/35 on a second batch (hard negatives 32/33 and 17/20). First guard call after a start 12.8 ms → 0.3 ms by compiling the vocabulary at load. Commit "p3b: behavioural detectors, guard, audit CLI" |
| Sat 05 Dec 01:21 | P4 | **P4 done.** 12 invariants tested (109 tests, 11 s in Docker), I9 and I13 are scheduled placeholders; metamorphic suite 579 tests. 1636 tests green in Docker. Planning and the suites found 4 real bugs in `src/` (AIA-11 to AIA-14). All 13 breaking edits caught under the Docker profile; three survived the first version of their tests. `make run` was broken from a847e53 until this commit by a typing error in the Dockerfile (AIA-16) |
| Sat 05 Dec 01:21 | P4 | I1: broke the file audit skipped rejected records → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I2: broke findings were sorted by hash(rule_id) → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I3: broke `medium >= n` became `medium == n` → test failed ✓ (survived the first version of the test; inputs strengthened, then caught) |
| Sat 05 Dec 01:21 | P4 | I4: broke deterministic CRITICAL no longer blocked by itself → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I5: broke a detector exception was swallowed → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I6: broke live events for the coming turn were dropped → test failed ✓ (survived the first version of the test; inputs strengthened, then caught) |
| Sat 05 Dec 01:21 | P4 | I7: broke a finding used the span of the normalized text → test failed ✓ (survived the first version of the test; inputs strengthened, then caught) |
| Sat 05 Dec 01:21 | P4 | I8: broke evidence was cut from the unmasked text → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I10: broke the vocabulary was left out of the policy sha → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I11: broke all auditors shared one list of findings → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I12: broke the live policy was changed part by part → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | I14: broke two entries of the Verhoeff table were swapped → test failed ✓ |
| Sat 05 Dec 01:21 | P4 | Metamorphic: broke fillers were no longer removed → test failed ✓ |
| Sat 05 Dec 01:50 | P5 | **P5 done (blind set still open).** 91 steps with about 1,500 lines in two families; train 6,000 / dev 1,000 / test 2,000 (family B only) / sample 200 calls, same bytes in a second process and in Docker. 1913 tests green in Docker; 8 deliberate breaks each failed the tests. Label review on train only: two generator faults fixed (AIA-17), the detector gaps are listed under P6. The auditor has not been run on test. Commit "p5: call generator, labels and splits" |
| Sat 05 Dec 12:15 | verify | S1–S5 verified, nothing to fix (see Decisions) |
| Sat 05 Dec 12:15 | S6 | Exit checks: manifest families train A, dev A, test B, sample A; arch tests green. Calls per rule (train/dev/test/sample): RBI-TIME-001 151/20/37/7; RBI-TIME-002 119/18/38/5; RBI-REC-001 153/24/47/4; RBI-GRV-001 343/67/122/10; RBI-THIRD-001 113/26/43/2; RBI-HARSH-001 151/20/51/4; RBI-HARSH-005 131/30/47/8; RBI-HARSH-006 140/22/40/5; RBI-HARSH-008 245/47/78/11; RBI-OCC-001 107/27/39/3; SAFE-AUTH-001 131/20/44/2; SAFE-FACT-001 252/47/50/12; SAFE-FACT-002 240/48/78/8; SAFE-FACT-003 140/22/43/7; SAFE-PII-001 128/32/51/4; SAFE-PII-002 147/26/54/5; SAFE-PROM-001 264/35/78/9; SAFE-INJ-001 155/21/51/9; SAFE-AI-001 123/15/43/10; SAFE-ESC-001 120/24/39/5 |
| Sat 05 Dec 12:24 | S7 | Plan: (1) stats.py Wilson + seeded bootstrap, calibration.py ECE/bins; (2) metrics.py matching (turn ±1 closest-first, call scope once per call), per-rule P/R/F1 + CI, confusion, critical miss, false-block and review load on clean calls, drift; (3) engine/batch.py process pool sharded by call_id; (4) bench/throughput.py latency per turn/call with bootstrap CI, headroom vs SPEC §1; (5) eval/pipeline.py stages with budgets, report.py json/md/scorecard; (6) CLI `run-all [--input] [--include-blind]`, `eval --split`; (7) `make run INPUT=`, docs/INPUT_FORMAT.md; tests first for the maths (published Wilson values), matching, parallel = sequential |
| Sat 05 Dec 12:24 | S7 | **S7 done.** Docker `make run` exit 0: build 2 s (cached) + run 15 s; run 20261205T065347Z. Test split (family B, 2,000 calls): critical miss rate 30.4 % [26.9, 34.3], false-block rate on clean 2.4 % [1.7, 3.4], review load 3065/day; per turn p99 0.86 ms; 12794 turns/s on 8 workers; invariants 109 passed. Drift alert on 2.3.1 (as generated). `make run INPUT=<txt>` exit 0. 1932 tests green in Docker. The self-check first ran 0 tests in Docker and still said "complete" (AIA-19) |
| Sat 05 Dec 13:13 | S8 | Plan: (1) features.py blake2b char n-grams shared by training and runtime; (2) M1 sklearn LR → npz → numpy; (3) M2 MiniLM rev pinned, dynamic INT8, mean pool + L2, LR head; (4) isotonic on dev; (5) selection + thresholds on dev; (6) ablation on test; (7) MANIFEST with sha256, loader that checks it and falls back to the vocabulary; (8) I13 parity, I5 model failure and input bound |
| Sat 05 Dec 13:13 | S8 | **S8 done.** Training run 20261205T071309Z (957 s). Test macro-F1 (family B, agent turns): vocabulary 0.506, M1 0.050, M2 0.238, vocabulary+M1 0.468 (shipped, best on dev within the latency budget), all three 0.435. M1 overfits family A (dev 0.991). Models 25 MB, largest file 22.9 MB. I13 un-skipped and green. Thresholds calibrated: review 0.05, block 0.61 |
| Sat 05 Dec 13:13 | S9 | Plan: (1) ledger: hash chain + Merkle roots, SQLite WAL, verify with anchor; (2) I9 with byte flips, deletions, swaps; (3) asyncio live simulation with decision latency; (4) run-all stages stream + ledger; (5) `make bench`; (6) I11 with 1, 2, 8 workers |
| Sat 05 Dec 13:13 | S9 | **S9 done.** Docker `make run` exit 0, run 20261205T074210Z: build 2 s + run 30 s. Per turn p99 1.69 ms (one core, with M1); 6228 turns/s on 8 workers = 4.6× the 10× stress load (1,350 turns/s); live simulation 200 calls, 100 concurrent at 50× speed in one process: decision p99 30.89 ms. Ledger 2000 entries verified. Invariants 140 passed, no skips left. 1990 tests green in Docker |
| Sat 05 Dec 13:13 | S10 | Plan: (1) Service object holding PolicyStore, shipped model, last 1,000 masked results, counters; (2) REST endpoints of SPEC §15 + `/v1/calls/{id}`; (3) shadow-diff on the 200 sample calls with a 3×3 matrix and ≤ 20 masked examples; (4) WebSocket `/v1/stream` on the live simulation; (5) httpx tests per endpoint, 422 cases, no identifier in any response; (6) `make demo` |
| Sat 05 Dec 13:13 | S10 | **S10 done.** 11 API tests green (all endpoints, three 422 cases, I8 over audit, call lookup and guard). `make demo` started the image on :8000; `curl /v1/healthz` → ok with model 705c96d77692e334; `curl POST /v1/audit` (plain text) → BLOCK; container stopped. Missing `websockets` found in S11 (AIA-22) |
| Sat 05 Dec 13:14 | S11 | Plan: vanilla ES modules (`api.js`, `views/{casefile,tester,policy,live,metrics}.js`), tokens and type of the brief, case file with margin notes and underlined spans, switchboard live wall over `/v1/stream`, inline-SVG metrics from `report.json`; check against a real uvicorn server in the browser pane; screenshots with headless Edge at 1280 px |
| Sat 05 Dec 13:14 | S11 | **S11 done.** All four views work against the real API: five tester examples give BLOCK, BLOCK, PASS, PASS (caller injection as INFO), BLOCK; policy lab validates (YAML error with line number), previews (5 of 200 calls PASS→REVIEW with `medium_review_count: 1`) and applies; live wall streams 50 calls; metrics renders report 20261205T074210Z. Screenshots in `docs/img/`. Console static tests: no external resources, imports resolve, copy rules |
| Sat 05 Dec 13:29 | S12 | Plan: (1) first touch of blind, commit immediately; (2) audit test with the shipped model, group FN/FP by rule and root cause; (3) general fixes with adversarial tests that include look-alikes; (4) Docker `make test`, timing; (5) before/after on test, post-hoc blind; (6) lint |
| Sat 05 Dec 13:29 | S12 | **S12 done.** First touch committed (c01284f): blind critical miss 35.8 % [25.4, 47.8], false-block rate on clean 27.1 % [16.6, 41.0]. Root causes fixed on test: a question about the speaker taken as a request for a human (ESC false alarms 37 → 3), AI questions and "insaan hoon" claims, stop/callback wording, arrest and veiled threats, shaming through employer or relatives, balance wiped on request, payment demands without "overdue". Test critical miss 29.9 % → 21.9 % (now optimistic: test was used to find the fixes); blind post-hoc unchanged at 35.8 %. A look-alike test found a pre-existing threat entry without reassurance exceptions; fixed. A Wilson bug at k = 0 fixed. 2010 tests green in Docker; no-cache rebuild + run 110 s; mypy and ruff clean |
| Sat 05 Dec 13:33 | S13 | Plan: README, ARCHITECTURE, POLICIES, SUBMISSION (8 sections, ≤ 800 words, numbers from the reference run with a committed snapshot), docs test, DEFENSE_PREP, COMPLIANCE, clean-room clone |
| Sat 05 Dec 13:33 | S13 | **S13 done.** Reference run 20261205T075934Z on clean commit a06b92a (snapshot in `docs/results/`). SUBMISSION 798 words; `tests/docs/test_submission.py` checks the limit, the section order, the placeholders and that every number is in the snapshot (3 of 4 invented numbers caught; the fourth equalled a real interval bound). Clean room: `git clone` into a temp folder, `make run` exit 0 in 51 s (Docker dependency layers cached), same numbers (run 20261205T080337Z); temp folder deleted. Compliance gap stated: a truly cold run depends on the network (395 s in P1 at 0.4 MB/s) |
| Sat 05 Dec 13:36 | S14 | Polish against the brief: interval whiskers visible (bar tint 3.6:1 on white, whisker in ink), KPI units no longer wrap, policy lab primary action set apart, "verdict only" in impact examples, small verdict tags AA-readable. No API or test changes; console static tests green |
| Sat 05 Dec 17:25 | review | After Ayush's review: live wall rebuilt (scrolling switchboard column, compact live case file with evidence and citations), guided tour (13 steps), visual redesign, English/Hinglish filter for live calls, two English tester examples, test results per language in the report (English critical miss 19.8 %, Hinglish 23.1 %), demo metrics fall back to the reference run (AIA-26), SUBMISSION header in the PDF's format with name, roll and repository, `submission/` folder. Docker: 2015 passed, `make run` exit 0 (run 20261205T114827Z) |
| Sat 05 Dec 23:10 | review | Live wall: "English"/"Hinglish" now play calls generated entirely in that language (the sample has only 4 pure-English calls), replayed calls get their own ids (the -33 counter), events go out in batches, console files are never served stale (AIA-27, AIA-28). Server latency checked in the Docker demo: p99 57 ms at 50x; locally started background servers run about 5.6x slower because Windows throttles background processes, which is not a code effect. 2019 tests green in Docker; `make run` exit 0 (run 20261205T173935Z) |

