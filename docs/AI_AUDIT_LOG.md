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
