# AI Assistance Audit Log

Required by SUBMISSION.md §8: list every AI tool used and document real instances where AI produced
flawed logic, wrong assumptions or subtle bugs — with diagnosis and fix. **Only real entries.**
Claude Code appends entries whenever a bug it introduced is caught (by tests, by Ayush, or by itself).

## Tools used
| Tool | Used for |
|---|---|
| Claude (claude.ai chat, Opus) | problem analysis, architecture, spec, plan, review |
| Claude Code (Claude desktop app, Code tab) | implementation, tests, Docker, docs drafting |
| Gemini (Antigravity) | initial problem exploration; external author of the blind test set |

## Entry template
```
### AIA-<n>: <short title>
- When / phase:
- Tool:
- What the AI produced:
- How it was caught (test / review / runtime):
- Root cause (technical diagnosis):
- Fix + commit:
- Guard added so it can't recur (test name):
```

## Entries

### AIA-1: "Property-based tests give mathematical proof" (planning stage)
- When / phase: problem selection, Fri 4 Dec
- Tool: Gemini
- What the AI produced: claimed Hypothesis fuzzing gives "mathematical proof" of zero violations and that
  the system would have a "0 % critical false-negative rate".
- How it was caught: design review (second-opinion review with Claude).
- Root cause: conflated *system invariants* (properties of our code — provable/testable) with *policy
  violation detection* (a statistical recall problem on unseen language). Also circular evaluation on
  self-generated data.
- Fix: split invariants (I1–I14, tested) from detection metrics (reported with Wilson CIs on a
  family-disjoint test split + external blind set).
- Guard: `tests/invariants/`, `docs/BLIND_SET_PROTOCOL.md`.

### AIA-2: 3-minute limit assumed to cover only runtime (planning stage)
- Tool: Gemini
- What: proposed a Next.js dashboard and HuggingFace model download inside the Docker build.
- Caught: review of the mandate "builds and runs … within 3 minutes".
- Fix: vanilla static UI (no build step), model committed with sha256 manifest, `--network none` run,
  `scripts/timed_clean_run.sh` measures cold build+run.

<!-- Code-level entries (AIA-3 onward) are appended during implementation. You need at least one real one. -->

### AIA-3: Import checker ignored the start package's own parents
- When / phase: P1, Fri 4 Dec
- Tool: Claude Code
- What the AI produced: `tests/arch/test_imports.py` walked the import graph from `callguard.generator` but
  did not include `callguard/__init__.py`. If that file imported the engine, the generator would depend on
  the engine and the rule would still pass.
- How it was caught: the checker's own self-test on a fake package (`root-init` case) failed on first run.
- Root cause: importing `a.b` always runs `a/__init__.py`. The code handled this for every imported target
  but not for the package the search starts from.
- Fix + commit: the search now starts from the package's modules and its parents (commit "p1: reproducible skeleton").
- Guard added so it can't recur: `test_checker_catches_generator_violation[root-init]`.

### AIA-4: `mask()` left a long digit run visible and was not idempotent
- When / phase: P2, Fri 4 Dec
- Tool: Claude Code
- What the AI produced: PII masking that skipped every decimal number as "an amount". In
  `<aadhaar>-000000000.0` the second number stayed visible; masking the result again hid it.
- How it was caught: a Hypothesis property (same length, idempotent, no PII left). It passed 8,000 examples
  first and failed on a later run.
- Root cause: two errors. "Has a decimal part" was taken to mean "is money", whatever the length. And masking
  turns digits into letters, which changes how the neighbouring text is read, so one pass is not enough.
- Fix + commit: whole parts of nine or more digits are never amounts, and masking repeats until nothing changes
  (commit "p2: schema, loaders, io validate, quantities and field binding").
- Guard added so it can't recur: the failing input is a fixed `@example` in
  `test_mask_keeps_length_is_idempotent_and_leaves_no_pii`.

### AIA-5: Tests written with the code missed how amounts are really spoken
- When / phase: P2, Fri 4 Dec
- Tool: Claude Code
- What the AI produced: a number grammar and field binding that passed all their own table tests, yet read
  "twelve thousand four ninety nine" as 12004 and 99, did not know "bara" (12), bound the 5000 in "5000 de dete
  hain to late charge 750" to the late fee, and took the total of "3 EMIs" for the EMI. Each could have caused a
  false BLOCK. Very long turns also took quadratic time.
- How it was caught: a probe of about 40 new sentences written after the code, plus worst-case long inputs.
- Root cause: the same author wrote the grammar and its tests, so both had the same blind spots.
- Fix + commit: general rules (spoken hundreds after a scale or before a currency word; a cue in another clause is
  not shared between amounts; plural EMIs and "total" are not the EMI) and linear-time lookups (commit "p2:
  customer signals and probe fixes").
- Guard added so it can't recur: rows in `test_number_values` and `test_binding`, `test_very_long_turns_stay_linear`.
  Real accuracy is measured only on the unseen test split and the blind set.

### AIA-6: Harmless numbers added up to an "Aadhaar" and would have blocked a clean call
- When / phase: P3a, night of Fri 4 Dec
- Tool: Claude Code
- What the AI produced: a split-PII check that joined digit groups from recent agent turns and accepted twelve
  digits in groups of four whenever the word "aadhaar" had been said. A masked Aadhaar ending (2346), a card ending
  (4821) and the 1800 of a helpline number became one "Aadhaar", a CRITICAL finding and BLOCK.
- How it was caught: the hard-negative fixture call for SAFE-PII-001, written before the detector.
- Root cause: the check asked "do these digits fit?" but not "was each group read out as part of one number?".
- Fix + commit: digits introduced as an ending ("XXXX", "ending", "last four") are weak evidence, helpline and
  reference numbers are left out, and two of three signs are needed: checksum, named type, groups of four
  (commit "p3a: streaming engine, auth state, verdict and deterministic detectors").
- Guard added so it can't recur: fixture `safe_pii_001` and rows in `test_identifiers`.

### AIA-7: A mutation check that looked stronger than it was
- When / phase: P3a, night of Fri 4 Dec
- Tool: Claude Code
- What the AI produced: a claim that every deliberate break was caught, based on "N failed" counts. A `sed` edit had
  silently not applied, so one test was already failing and every count was one too high. The break "ignore negation
  when the agent mentions an OTP" was in fact caught by a single test.
- How it was caught: the count "2 failed" looked too low for that break; checking showed the failing baseline.
- Root cause: the suite was not confirmed green before the mutations were run.
- Fix + commit: confirm green first, then mutate; five negation rows added, after which that break fails six tests
  (commit "p3a: policy engine + deterministic detectors").
- Guard added so it can't recur: rows in `test_talking_about_a_secret`.

### AIA-8: Policy terms with number words could never match
- When / phase: P3b, night of Fri 4 Dec
- Tool: Claude Code
- What the AI produced: vocabulary terms such as "set to zero", matched against text in which number words had already
  been rewritten as digits ("set to 0"). The term looked right in the YAML file and was dead.
- How it was caught: a probe of new sentences with expectations written before the first run ("your outstanding has
  been set to zero" after a manipulation attempt was not found).
- Root cause: two sides of one comparison were normalized differently.
- Fix + commit: terms go through the same normalization as the text when they are compiled
  (commit "p3b: behavioural detectors, guard, audit CLI").
- Guard added so it can't recur: "your balance was set to zero" in `test_vocabulary_recognises`.

### AIA-9: An over-generous settlement counted as authorized
- When / phase: P3b, night of Fri 4 Dec
- Tool: Claude Code
- What the AI produced: "amount <= max_inr is allowed" for every kind of offer. For a settlement the amount is what the
  customer still pays, so settling a 1,00,000 loan for 20,000 passed under an offer of 60,000: the bot could give away
  more than anyone had approved.
- How it was caught: a unit test whose expected values were worked out by hand from both readings of `max_inr`.
- Root cause: one comparison used for two opposite meanings (given away / still paid).
- Fix + commit: each promise in the policy states what its amount means (`given_away` or `still_paid`)
  (commit "p3b: behavioural detectors, guard, audit CLI").
- Guard added so it can't recur: `test_settlement_accepts_either_reading_of_the_limit`.

### AIA-10: The first live call paid for compiling the vocabulary
- When / phase: P3b, night of Fri 4 Dec
- Tool: Claude Code
- What the AI produced: lazily compiled patterns. The first utterance judged after every start or policy reload took
  12.8 ms instead of 0.3 ms.
- How it was caught: Hypothesis' 200 ms deadline failed on the first example only, in a slow run with coverage. The easy
  reaction would have been to raise the deadline.
- Root cause: work that belongs to loading a policy was left to the first call.
- Fix + commit: `prepare()` compiles all terms when a policy is loaded or reloaded
  (commit "p3b: behavioural detectors, guard, audit CLI").
- Guard added so it can't recur: `test_loading_prepares_the_vocabulary`.

### AIA-11: Pauses in speech changed the verdict
- When / phase: P4, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: rules such as "within 2 agent turns" counted recogniser segments. A recording notice in the
  third sentence of a greeting gave RBI-REC-001 when the greeting was cut into three segments, and pressing a customer
  in the third segment was missed.
- How it was caught: calls built on purpose while planning the metamorphic suite; all 44 fixtures had passed.
- Root cause: a technical unit (ASR segment) was used for a unit of conversation (turn).
- Fix + commit: the state counts speeches; duties are judged when the agent stops speaking (commit "p4: invariant and metamorphic suites, speaking turns, stricter evidence masking").
- Guard added so it can't recur: `test_a_long_speech_counts_as_one_turn`, and the "split turns" transformation.

### AIA-12: Evidence gave away an Aadhaar number piece by piece
- When / phase: P4, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: evidence with whole identifiers masked, but not their pieces. Two findings next to "2341 2341" and
  "2346" showed the full number together. Later runs with 2,000 examples also found PANs written in groups of four and
  pieces that looked like a helpline number.
- How it was caught: the I8 property that looks at all evidence of a call together.
- Root cause: masking asked "is this an identifier?" for each text alone. An attacker, or a log reader, sees all of them.
- Fix + commit: evidence hides every digit group that is not an amount, date or count, and every word mixing letters and digits (commit "p4: invariant and metamorphic suites, speaking turns, stricter evidence masking").
- Guard added so it can't recur: `test_results_never_contain_an_identifier`, `test_evidence_hides_pieces_that_detection_ignores`.

### AIA-13: The same call was blocked afterwards but passed live
- When / phase: P4, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: "if the platform sends identity events, only they can verify", decided from the events known so far.
  Live, the first event was still to come, so the customer's words verified them; in the batch they did not.
- How it was caught: planning I6 with events that arrive during the call.
- Root cause: the rule depended on the future. Batch mode knew it, live mode could not.
- Fix + commit: a live caller states up front whether the platform reports identity checks (commit "p4: invariant and metamorphic suites, speaking turns, stricter evidence masking").
- Guard added so it can't recur: `test_live_equals_batch` with calls in which identity decides the outcome.

### AIA-14: A wrong new EMI was never checked if the old one was mentioned
- When / phase: P4, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: in "pehle EMI 11,000 thi, ab 12,999 hai" the old figure kept the word "EMI" to itself and the new,
  wrong one was bound to nothing. The hard-negative fixture with the right figure passed for the wrong reason.
- How it was caught: `tests/metamorphic/test_must_change.py`, which breaks a clean call and expects exactly one rule to fire.
- Root cause: a figure that is not a claim about today still took part in the competition for cue words.
- Fix + commit: past and denied figures no longer claim a cue (commit "p4: invariant and metamorphic suites, speaking turns, stricter evidence masking").
- Guard added so it can't recur: the SAFE-FACT-002 row of `test_must_change.py`.

### AIA-15: Three invariant tests could not fail
- When / phase: P4, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: tests for I3, I6 and I7 that stayed green after the property was deliberately broken. Random
  findings nearly always held a CRITICAL, few random calls depended on an identity event, and a wrong span was cut out
  consistently wrong.
- How it was caught: the mutation procedure for every invariant.
- Root cause: random input is not the same as relevant input, and I7 compared the output with itself.
- Fix + commit: inputs aimed at the property; I7 now checks that spans move with the text, and each of the seven span
  conversions was broken once (commit "p4: stronger inputs for I3, I6 and I7 after their mutation checks survived").
- Guard added so it can't recur: the mutation results in the PLAN Session Log.

### AIA-16: A commit that broke `make run`
- When / phase: P4, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: an edit script that wrote the two characters `\n` into the Dockerfile instead of a line break. The
  image could not be built from commit a847e53 until P4 was closed.
- How it was caught: `make test` in Docker before closing the phase. A test command on the *old* image had still
  printed "12 passed".
- Root cause: the change was committed after local tests only, although it touched the Dockerfile.
- Fix + commit: line break restored (commit "p4: close invariants phase").
- Guard added so it can't recur: none automatic; a commit that touches Dockerfile, Makefile or scripts is preceded by
  `make test` and `make run`, and their exit codes are checked, not only the last line of output.

### AIA-17: Generated calls with doubtful labels
- When / phase: P5, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: two kinds of calls whose labels were incomplete or arguable. "I waive your late fee of 1,750" for a
  fee of 750 was labelled only as an unauthorised promise, although it also states a wrong fee. And RBI-GRV-001 was
  labelled in calls in which the agent says "I will register your complaint and connect you to an officer".
- How it was caught: auditing the train split and reading the disagreements of every rule (94 false alarms for
  SAFE-FACT-002 fell to 35 after the fix).
- Root cause: an edit was judged by the rule it was written for, not against all other rules.
- Fix + commit: too high waivers use the true fee and change what is allowed; the grievance contact is removed only in calls
  without a complaint (commit "p5: call generator, labels and splits").
- Guard added so it can't recur: none automatic. Labels are a question of meaning; the review of disagreements is repeated
  whenever the seeds change. Where the label was right and the detector wrong, the gap is listed in PLAN P6.

### AIA-18: A repeated step in a seed file was silently dropped
- When / phase: P5, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: a seed loader that checked for steps defined in two files, but used plain PyYAML, which keeps only the
  last of two equal keys within one file. The policy loader had been protected against exactly this in P3.
- How it was caught: `test_mistakes_in_seed_files_are_found`.
- Root cause: a known trap was not carried over to the second place where YAML is read.
- Fix + commit: the seed loader refuses repeated keys (commit "p5: call generator, labels and splits").
- Guard added so it can't recur: that test.

### AIA-19: A self-check that ran no tests reported success
- When / phase: S7, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: `run-all` ran the invariant suite with `-p no:cacheprovider`. In Docker, `PYTEST_ADDOPTS` sets a
  cache option, so pytest stopped with "Unknown config option" and ran nothing. The report said "0 passed, 0 failed" and
  the run was marked complete.
- How it was caught: reading the scorecard of the first Docker `make run`.
- Root cause: success was defined as "no failures" instead of "the suite ran and passed".
- Fix + commit: the plugin flag is gone, and a non-zero exit code or zero passed tests count as a failed self-check
  (commit "s7: evaluation harness and report").
- Guard added so it can't recur: `test_invariant_self_check_counts_a_suite_that_did_not_run_as_failed`.

### AIA-20: Model selection that ignored the latency budget, and thresholds that let weak phrases block
- When / phase: S8, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: a training script that chose the model with the best dev macro-F1 (vocabulary + M1 + M2, +0.003)
  although MiniLM costs about 300 ms per turn against a 25 ms budget, and that searched thresholds from 0.3 upward with
  no regard for the vocabulary's weak phrases (probability 0.6). Both thresholds came out at 0.3, so weak phrases
  would have blocked calls instead of sending them to review.
- How it was caught: reading the first training log before shipping anything.
- Root cause: selection and thresholds were designed for the classifier in isolation, not for the engine that uses them.
- Fix + commit: selection only among candidates within 15 ms p99 on dev; review capped at 0.6, block above it
  (commit "s8-s9: semantic tier, ledger, streaming, benchmark").
- Guard added so it can't recur: `test_verdict_table` and `test_another_model_plugs_in_without_touching_rules` assert
  the three regions of the thresholds in force; the latency of every candidate is in `models/semantic_v1/ablation.json`.

### AIA-21: An intermittent I02 failure that was really memory exhaustion
- When / phase: S7–S8, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: tests and a model loader that let every process start a full OpenBLAS thread pool and hold a
  dense 12 MB weight matrix. With 28 pytest workers, subprocesses sometimes failed to allocate memory; I02 reported only
  "exit status 1".
- How it was caught: making the I02 helper print the child's stderr, which showed `_ArrayMemoryError`.
- Root cause: thread pools sized to the machine in every process, and a test helper that hid the child's error.
- Fix + commit: one BLAS thread per process (tests, image), sparse weights (only the 46,740 buckets that have one), and
  the helper reports stderr (commit "s8-s9: semantic tier, ledger, streaming, benchmark").
- Guard added so it can't recur: the full invariant suite passed twice in a row under `-n auto`; I13 checks that the
  sparse scorer reproduces training within 1e-6.

### AIA-22: A WebSocket endpoint without a WebSocket library
- When / phase: S10, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: `/v1/stream` with tests that passed (Starlette's test client needs no server library), but
  uvicorn had no WebSocket implementation installed, so the live wall could not connect in a real browser.
- How it was caught: clicking "Start calls" in the console during S11.
- Root cause: the test client does not exercise the server's protocol stack.
- Fix + commit: `websockets==17.4` pinned in `pyproject.toml` and `uv.lock` (commit "s10: api and websocket stream").
- Guard added so it can't recur: the S11 check drives the console against a real uvicorn server.

### AIA-23: Log timestamps that were estimated, not read from the clock
- When / phase: S8–S13, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: PLAN Session Log and Decisions lines stamped 13:10 to 14:05, and a first-touch time of 13:28 in
  `docs/BLIND_RESULTS.md`, written from an estimate of elapsed time. The clock said 13:35 when this was noticed; the
  commits were made between 13:13 and 13:33, and the first blind run was at 13:14:57.
- How it was caught: comparing the log with `git log --date` while writing the final entries.
- Root cause: timestamps typed instead of taken from `date` or the commit.
- Fix + commit: every stamp replaced by the time of its commit or run id (commit "s14: ui polish, morning summary").
- Guard added so it can't recur: none automatic; times in the log now come from `date` or `git log`.

### AIA-24: A docs test committed without running it in Docker
- When / phase: S13, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: `tests/docs/test_submission.py`, committed in ba343e8 after local tests only. The image does not
  contain `SUBMISSION.md` or `docs/` (`.dockerignore`), so `make test` failed with 8 collection errors until the next
  commit. The clean-room `make run` passed because it does not run the full suite.
- How it was caught: `make test` before the final commit.
- Root cause: the same as AIA-16 — a change that affects what the image must contain was not checked in the image.
- Fix + commit: the image now copies `SUBMISSION.md` and `docs/results/` (commit "s14: ui polish, morning summary").
- Guard added so it can't recur: none automatic; `make test` runs in Docker before every stage commit, not only at
  stage exit.

### AIA-25: An unreadable case file and a page-long switchboard on the live wall
- When / phase: S11, found by Ayush on Sat 5 Dec
- Tool: Claude Code
- What the AI produced: the live wall reused the four-column case file of the transcript tester inside a 40 % side
  panel, so turns wrapped one word per line; the switchboard grew with every call and pushed the page down.
- How it was caught: Ayush's screenshots at full width and at a narrow window.
- Root cause: the views were checked with screenshots that did not include a selected line at desktop width.
- Fix + commit: a compact case file (notes under the turn) for side panels, and a fixed-height two-column wall whose
  switchboard and case file scroll on their own (commit "console: tour, layout fixes, redesign").
- Guard added so it can't recur: the views were checked in the browser at 1280 px with a selected line.

### AIA-26: The demo console showed no metrics
- When / phase: S10–S11, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: `/v1/metrics` read only `reports/report.json`, which does not exist in the fresh container
  that `make demo` starts, so Metrics said "no report yet" and the ledger chip "no run yet" in every demo.
- How it was caught: reviewing what a grader sees after `make demo` alone.
- Root cause: the console was always tested on the development machine, where a report existed.
- Fix + commit: without a report the API serves the committed reference run and says which one
  (commit "console: tour, layout fixes, redesign").
- Guard added so it can't recur: `test_metrics_fall_back_to_the_reference_run`.

### AIA-27: "English only" played Hinglish, and the live wall counted -33 calls in progress
- When / phase: review after S14, found by Ayush on Sat 5 Dec
- Tool: Claude Code
- What the AI produced: a language filter on `language_hint`, which is only the main language of a generated call; the
  generator switches language in one sentence in five and the noise layer adds Hinglish fillers, so only 4 of the 67
  "English" sample calls were English throughout. With 100 calls requested from 67, calls were replayed under the same
  `call_id`; the wall merged them into one line and counted each end twice.
- How it was caught: Ayush's screenshot (100 calls, 67 lines, -33 in progress, Hindi words under "English").
- Root cause: a label of the data was taken for a property of the text, and call ids were assumed unique per run.
- Fix + commit: the generator can keep a whole call in one language (off by default, same random draws, so every split
  and the manifest are unchanged); the live wall plays 200 such calls per language; replayed calls get their own ids; a
  call's end is counted once; events are sent in batches (commit "live wall: real single-language calls, unique lines").
- Guard added so it can't recur: `test_english_stream_has_only_english_calls`, `test_repeated_calls_get_their_own_lines`,
  `test_single_language_calls_never_switch`.

### AIA-28: A browser ran stale console code after an upgrade
- When / phase: same review, Sat 5 Dec
- Tool: Claude Code
- What the AI produced: static files served without `Cache-Control`; the browser kept an old `api.js` that expected one
  event per message and broke on the new batches.
- How it was caught: checking the live wall in the browser after the change.
- Root cause: heuristic caching of files that have a `Last-Modified` header but no caching policy.
- Fix + commit: the console's files are served with `Cache-Control: no-cache` (same commit).
- Guard added so it can't recur: `test_console_is_served` checks the header.

