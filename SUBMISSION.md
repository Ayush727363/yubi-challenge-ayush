# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Ayush Dwivedi
**Institution & Roll Identifier:** VIT | 23BCE1539
**GitHub Repository Link:** https://github.com/Ayush727363/yubi-challenge-ayush
**Target Commit Hash:** 6d87dbc73ea22caf551a570d3a4da246d3175b51

Numbers: run 20261205T075934Z, commit a06b92a (`docs/results/`).

## 1. Problem Definition

An AI voice agent makes 100,000 lending calls a day. Each call must respect the RBI recovery Directions (calling hours,
recording notice, no threats, shaming or false consequences) and house rules (no figures that contradict the record,
no identifiers spoken, no account details before verification, no unauthorised promises, honesty about being an AI).
We build the auditor: one verdict per call (PASS, REVIEW, BLOCK) with cited, masked evidence.

## 2. Solution Approach

A compliance officer's day: (1) `make run` prints per-rule precision and recall with intervals. (2) The live wall shows
calls as lamps; a red lamp opens the case file with the offending sentence underlined and the rule cited. (3) A new
circular arrives: the officer edits a YAML rule, previews old→new verdicts on 200 sample calls, applies it; every
later verdict names the new policy sha. (4) The agent asks the guard before speaking; BLOCK stops the sentence.

Trade-offs: facts are checked exactly, only tone needs a model; rules are data, so policy changes need no deploy;
one engine serves guard, stream and batch, so parity is testable.

## 3. User Interface Design

A telephone exchange crossed with a case file, in plain ES modules: live wall as a switchboard, transcript tester
with margin notes per finding, policy lab with impact preview, metrics as SVG. Colours mean verdicts only.

## 4. System Architecture & Technical Approach

Per turn: normalize once (Hinglish numbers, dates, fillers; offsets kept), extract quantities, bind them to
record fields, update an immutable call state, run each rule's detector. Verdict = join in the
lattice PASS < REVIEW < BLOCK: any deterministic CRITICAL, or semantic CRITICAL with p ≥ 0.61, blocks; HIGH, two
MEDIUM, semantic CRITICAL with p ≥ 0.05, or a failed check reviews. Risk = 100·(1 − Π(1 − wᵢcᵢ)), exact fractions.
Facts: rate within 0.01 points; amounts within ₹1 or 0.5 %, 2 % when hedged. Semantics: vocabulary plus logistic
regression on blake2b-hashed character n-grams, isotonic calibration and thresholds chosen on dev (≤ 2 % of clean
calls reviewed; block precision ≥ 0.95). Intervals: Wilson for proportions, seeded bootstrap for percentiles.

## 5. Invariants, Concurrency & Edge Conditions

Fourteen invariants are property tests, each mutation-checked: conservation, determinism across processes, monotone
verdicts, critical dominance, fail-closed, stream/batch parity, evidence spans, no PII egress, ledger tamper detection,
version pinning, isolation across 1–8 workers, atomic hot reload, scorer parity, checksums. All 140 pass inside
`make run`. Adversarial cases: identifiers split over turns or spoken as words, injection, look-alikes ("we never
ask for your OTP"), ASR noise, missing record fields.

## 6. Empirical Benchmarks & Performance Metrics

Environment: i7-14700HX, 8 CPUs and 5.8 GB in Docker, Python 3.12, offline. Assumptions: 18 turns per
call over 11 hours gives 45 turns/s on average, 135 at a 3× peak, 1,350 at 10× stress.

| Measure | Test (2,000) | Blind (120) |
|---|---|---|
| Critical miss rate | 21.9 % [18.8, 25.5] | 35.8 % [25.4, 47.8] |
| False blocks, clean calls | 3.3 % [2.4, 4.5] | 27.1 % [16.6, 41.0] |
| Reviews per day | 5,634 | 12,500 |

Latency per turn on one core: p50 0.29 ms, p99 1.41 ms [1.33, 1.54]. Eight workers: 8,359 turns/s, 6.2× the stress
load. Live simulation, 100 concurrent calls in one process: decision p99 35.21 ms. `make run`: 25 s run, 110 s with a
rebuild without layer cache.

## 7. Trade-Off Analysis & Scalability Limits

Generalisation is the limit, not speed. Blind misses 35.8 % of critical labels and falsely blocks 27.1 % of clean
calls, against 21.9 % and 3.3 % on test: the vocabulary and the test phrasings share one author. The classifier made
this visible: macro-F1 0.908 on dev, 0.468 on test, below the vocabulary alone (0.506); it was shipped because the
protocol chooses on dev. MiniLM generalised no better at about 300 ms per turn. At 10×, the single SQLite ledger writer
and single guard process are the bottlenecks: shard the ledger by call id with Merkle-anchored heads; run stateless
guards behind a balancer.

## 8. AI Assistance Audit Log

Tools: Claude Code (Opus 5.5) wrote most code, tests and documents; I reviewed, decided and ran checks. Twenty-eight
real mistakes are logged in `docs/AI_AUDIT_LOG.md`. Code-level example (AIA-21): the M1 scorer loaded a dense
12 MB weight matrix and every process started a full OpenBLAS thread pool; under 28 test workers the I02 subprocess
failed to allocate memory and reported only "exit status 1". Printing the child's stderr exposed it; the fix keeps
only the 46,740 weighted buckets and one BLAS thread per process.
