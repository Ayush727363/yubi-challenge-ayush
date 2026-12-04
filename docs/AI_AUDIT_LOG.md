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
