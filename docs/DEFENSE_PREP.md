# Defense preparation

Answers point at files in this repository. Numbers are in `reports/report.json` of the latest run; quote the
run id when you cite one.

## 25 likely questions

1. **Why not an LLM as the judge?** The runtime must be offline, CPU-only, deterministic and fast (p99 budget
   25 ms per turn). An LLM judge is none of these, and its verdict cannot be reproduced byte for byte (I2).
   Facts (rates, amounts, identifiers, order of events) need exact checks, not opinions. The model we do use
   (M1/M2) only judges tone and intent, is calibrated, and every probability carries a threshold chosen on dev.
2. **False positives or false negatives: which is worse?** A missed CRITICAL (threat, PII leak, wrong rate) harms a
   customer and breaks a regulation; a false alarm costs a reviewer a minute. So CRITICAL deterministic findings
   block, uncertain ones go to review, and the review threshold follows a budget (≤ 2 % of clean calls). The
   report shows both sides: critical miss rate with its Wilson upper bound, and false blocks and reviews per day.
3. **How does it scale 10×?** About 1,350 turns/s at 10× stress (SPEC §1). Calls are independent, so processes
   scale with cores (`engine/batch.py`, sharded by call id); the measured headroom is in the report. Limits:
   one SQLite writer for the ledger (shard it and anchor shard heads), and MiniLM CPU time (M0+M1 fallback).
   See `docs/ARCHITECTURE.md`.
4. **Is it deterministic?** Yes: seeded generation, stable blake2b hashing (never `hash()`), sorted outputs,
   `PYTHONHASHSEED=0`, single-threaded ONNX sessions, no wall-clock timeouts in decisions.
   `tests/invariants/test_i02_determinism.py` runs the CLI in separate processes and compares bytes.
5. **Why rules plus a classifier, not one of them?** Rules give exact, cited evidence and change without
   retraining; the classifier generalises wording the vocabulary has never seen. The ablation table shows what
   each adds on unseen phrasings (family B).
6. **How honest is your test set?** Family B is phrasing the training never saw, but I wrote it, and I also wrote
   the vocabulary. So test measures unseen phrasing, not an unseen author. The blind set (other authors, read
   only through `callguard eval --split blind`) is the stronger check; its first result was recorded before any
   change (`docs/BLIND_RESULTS.md`).
7. **Invariant tests are not proofs. Why trust them?** Each invariant is a property test with generated inputs,
   and each was mutation-checked: I broke the property in `src/` on purpose and confirmed the test failed
   (PLAN Session Log). Three survived their first version and were strengthened. That is evidence, not proof.
8. **What happens when a detector crashes?** The exception becomes a `SYS-DEGRADED` finding and the call goes to
   review (fail closed, I5). Never swallowed.
9. **What if the model files are missing or altered?** Every file is checked against `MANIFEST.json`; on a
   mismatch the vocabulary alone is used and the report and CLI say so (`model_degraded`).
10. **How do you stop PII from leaking?** Evidence is masked when a finding is built, so no output path can
    forget it; masking is looser than detection (any 9+ digit run). I8 checks verdicts, ledger, CLI and API
    responses, also for identifiers split across turns.
11. **Why Wilson intervals?** Rare violations give small counts; the normal approximation breaks at 0 or n
    successes and can leave [0, 1]. Wilson stays inside and is checked against Newcombe's published values.
12. **How are thresholds chosen?** On dev only: review is the lowest threshold that sends ≤ 2 % of clean dev calls
    to review; block is the lowest above it with pooled precision ≥ 0.95 and above the vocabulary's weak score,
    so a weak phrase still means review.
13. **Why isotonic calibration?** Monotone, no shape assumption, and cheap at runtime (interpolation).
    Downside: coarse with few positives; the reliability diagram in the console shows it.
14. **How do you match findings to labels?** Turn-scope: same rule, turn ±1, one-to-one, closest first. Call-scope:
    same rule, once per call. INFO never counts. Code: `eval/metrics.py`, tested with hand-written cases.
15. **How does the live guard work?** It replays the call so far, then runs the same detectors on the proposed
    sentence without changing the call (`engine/guard.py`). Exit codes 0/3/4 for allow, review, block.
16. **Why is the ledger trustworthy?** Each entry's hash covers the previous hash; change, deletion or reorder breaks
    the chain (I9 tests each). A cut-off tail is caught against the anchor (entries, head) and the hourly Merkle
    roots printed in the report, which production would publish elsewhere.
17. **What about Hinglish and romanized Hindi?** Number words, dates ("10 tareekh") and fillers are normalized in
    both; the generator writes them with its own tables so the two cannot share a mistake.
18. **How do you avoid overfitting to your own generator?** Labels come from how a call is built, never from
    detectors (architecture test). Test uses only family B. Detector fixes in S12 were analysed on test errors by
    root cause and had to be general; the blind set was never opened.
19. **Can a caller trick the guard?** A caller's injection attempt is INFO; the violation is the agent complying.
    Adversarial tests cover spelled-out digits, identifiers split over turns, homophones and fillers.
20. **What is the latency budget made of?** Normalization and extraction (~1 ms), detectors, and the semantic
    model; the model selection rule only accepts candidates within 15 ms p99 on dev.
21. **Why multiprocessing, not threads?** CPU-bound Python; processes avoid the GIL. A call never crosses a process,
    so there is no shared state to lock.
22. **What if the record is missing a field?** Checks that need it report `SYS-DEGRADED` when the agent states a
    figure that cannot be verified; the call does not pass silently.
23. **How do you handle a new regulation?** A new pack with `effective_from`; rules are chosen by call date, so old
    calls keep the old rules (`rbi_recovery_2022.yaml` vs `rbi_recovery.yaml`).
24. **Why should the 2026 RBI Directions apply to an AI?** They do not mention AI. Our interpretation: the agent
    performs a recovery agent's task, so the same conduct applies. Stated in `docs/POLICIES.md`.
25. **What would you do with another week?** Real ASR transcripts, a second author for family B, per-class
    thresholds, a shard-per-ledger design, and a human review loop feeding hard negatives back.

## Five live "change the constraint" twists

1. **Calling window becomes 09:00–18:00.** `policies/rbi_recovery.yaml`, RBI-TIME-001:
   `params: {..., start: "09:00", end: "18:00", ...}`. In the console: policy lab, preview impact, apply.
2. **One MEDIUM finding is enough for review.** `policies/thresholds.yaml`: `medium_review_count: 1`. The preview
   shows PASS→REVIEW moves on the 200 sample calls.
3. **A new threatening phrase must be caught.** `policies/lexicon.yaml`, class THREAT: add the phrase as a strong
   entry. Strong vocabulary evidence is deterministic, so the turn blocks.
4. **Recording notice must come in the very first speech.** `policies/rbi_recovery.yaml`, RBI-REC-001:
   `within_agent_turns: 1`.
5. **Rates may differ by up to 0.25 points (rounding on the call).** `policies/core_safety.yaml`, SAFE-FACT-001:
   `rate_abs: 0.25`. Fact tolerances are parameters, not code.

## Known limitations (say them before you are asked)

- Synthetic data: one author for seeds and vocabulary; test is unseen phrasing, not unseen authors.
- Calibration is fitted on family A dev; probabilities on other phrasing can be over-confident.
- Text only: no audio, so no tone of voice; ASR errors are simulated, not real.
- The ledger has one writer; truncation needs the published anchor.
- Detector gaps found on test were fixed in S12; the blind set barely moved (post-hoc), so the fixes mostly
  learned my own phrasing. Quote blind for generalisation.
- The shipped classifier (M1) helps on dev but hurts on unseen phrasing (test macro-F1 below the vocabulary
  alone); it was shipped because the protocol says "choose on dev", and the report says so.
