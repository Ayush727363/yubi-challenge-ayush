# CallGuard

CallGuard audits the calls of an autonomous AI voice agent for policy violations and safety breaches: harsh
recovery practices under the RBI Directions, wrong figures, leaked identifiers, early disclosure, broken promises,
manipulation, and an agent that claims to be human. It works as a **live guard** (check the agent's next
sentence before it is spoken), as a **streaming audit** and as a **batch audit**, with one engine for all three.

VIT x Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification.

## Run it

Requires Docker and GNU make (on Windows also Git for Windows, for `bash`).

```
make run
```

This builds the image (dependencies pinned by `uv.lock`, base images by digest) and runs the whole pipeline
offline (`--network none`, no bind mounts): generate the test split, audit it on all cores, evaluate it, evaluate
the held-out blind set (aggregates only), run the invariant suite, benchmark, write the ledger, and print the
scorecard. Reports land in `reports/report.json` and `reports/report.md`.

Without make:

```
docker build -t callguard .
docker run --name cg-run --network none callguard
docker cp cg-run:/app/reports/. reports/
docker rm cg-run
```

Timing on the reference laptop (i7-14700HX, 16 GB): the run itself takes 25 s; a rebuild without layer cache plus
the run takes 110 s (`reports/timing.json`). `make timed-clean-run` measures a truly cold run (it clears **all** Docker
build cache, so it asks first).

## What the scorecard shows

From run `20261205T075934Z` (commit `a06b92a`):

| | Test split (2,000 calls, unseen phrasings) | Blind set (120 calls, other authors) |
|---|---|---|
| Critical miss rate (95 % CI) | 21.9 % [18.8, 25.5] | 35.8 % [25.4, 47.8] |
| False blocks on clean calls | 3.3 % [2.4, 4.5] | 27.1 % [16.6, 41.0] |
| Reviews per day at 100,000 calls | 5,634 | 12,500 |
| Verdict accuracy | 86.8 % | 66.7 % |

Per turn on one core: p50 0.29 ms, p99 1.41 ms. Throughput on 8 workers: 8,359 turns/s, 6.2× the 10× stress load
of 1,350 turns/s. All 140 invariant tests pass inside the run. Per-rule precision and recall with Wilson intervals,
the confusion matrix, drift per bot version, the semantic ablation and the ledger anchors are in `reports/report.md`.

**Read the blind column.** The test split is phrasing the system never saw, but its author also wrote the
vocabulary, and S12 fixed detectors by looking at test errors. The blind set (written by others, never opened) is
the honest measure of generalisation. See `docs/BLIND_RESULTS.md`.

## Architecture

```mermaid
flowchart LR
  IN[Transcript + customer record<br/>+ platform events] --> IO[io: tolerant load,<br/>rejects with reasons]
  IO --> N[normalize: numbers, dates,<br/>fillers, offset map]
  N --> X[extract: quantities, bindings,<br/>PII, signals, identity]
  X --> S[immutable call state]
  P[policies/*.yaml] --> D
  M[semantic: vocabulary + M1,<br/>calibrated] --> D
  S --> D[detectors: one function<br/>per detector type]
  D --> V[verdict: lattice join,<br/>risk score]
  V --> L[hash-chained ledger]
  V --> R[report, API, console]
```

Each turn: normalize once, extract facts and signals, advance an immutable state, run every rule in force for the
call's date and campaign, join the findings into PASS / REVIEW / BLOCK. A detector that crashes produces
`SYS-DEGRADED`, so an unchecked call never passes. Evidence is masked when a finding is built. Details:
`docs/ARCHITECTURE.md`; rules and their legal basis: `docs/POLICIES.md`.

## Commands

| Command | What it does |
|---|---|
| `make run` | Build and run the full pipeline offline; print the scorecard |
| `make run INPUT=calls.jsonl` | Audit your own file instead (JSONL or plain text), still offline |
| `make test` | Full test suite inside Docker (2,019 tests) |
| `make test-fast` | Quick tests locally with uv |
| `make demo` | Compliance Console on http://localhost:8000 |
| `make bench` | Longer benchmark: 1 vs N workers, latency, live simulation at 10/50/100 calls |
| `make train` | Offline: train, calibrate and export the semantic models (needs the network once) |
| `make lint` | Lock-file check, ruff, mypy (strict) |
| `make timed-clean-run` | Time a cold `make run` (clears all Docker build cache, asks first) |
| `callguard audit --input F --out R` | Audit a file into one result per line |
| `callguard guard --state call.json --text "..."` | Live guard: exit 0 allow, 3 review, 4 block |
| `callguard eval --split test --out r.md` | Evaluate one split (blind: aggregates only) |
| `callguard generate --check` | Prove the generated data equals `data/manifest.json` |
| `callguard ledger verify --entries N --head H` | Recompute the hash chain against the report's anchor |

## Run on your own transcripts

```
make run INPUT=path/to/calls.jsonl
```

JSONL needs only `call_id` and `turns`; plain text needs lines starting with `AGENT:` or `CUSTOMER:`. Add the
customer record to check figures, and labels to get precision and recall for your file. Format and examples:
`docs/INPUT_FORMAT.md`.

## Compliance Console

`make demo`, then open http://localhost:8000.

| Live wall | Transcript tester |
|---|---|
| ![Live wall](docs/img/live_wall.jpg) | ![Transcript tester](docs/img/transcript_tester.jpg) |
| **Policy lab** | **Metrics** |
| ![Policy lab](docs/img/policy_lab.jpg) | ![Metrics](docs/img/metrics.jpg) |

Edit a rule in the policy lab, preview its impact on 200 sample calls (old→new verdict matrix), apply it, and the
next audit uses the new policy version.

On the first visit a guided tour (13 steps, Back/Next, arrow keys, Esc to leave) walks through every view; "Take the
tour" replays it. The live wall can play the mixed sample calls, or calls generated entirely in English or entirely in Hinglish (the
sample mixes languages within a call, as real Indian calls do). `make demo` starts a fresh
container: until `make run` writes a report there, Metrics shows the committed reference run.

![Guided tour](docs/img/tour.jpg)

## Evaluation data

`callguard generate` builds labelled calls from the grammars in `data/seeds/`. Labels come from how a call is built,
never from the detectors; the generator imports nothing of CallGuard but the input schema (architecture test).

- `test` uses only paraphrase family B; `train` and `dev` only family A. No line occurs in both.
- `data/sample/calls.jsonl` has 200 readable calls; the other splits are regenerated with identical bytes.
- About 45 % of the generated calls break a rule, far more than real traffic, so that every rule can be measured.
- The blind set `data/blind/` was written by others and is read only by `callguard eval --split blind`.

## Repository map

```
src/callguard/   engine/ detectors/ policy/ normalize/ extract/ semantic/ generator/ eval/ bench/ ledger/ api/
policies/        rule packs, vocabulary, thresholds, JSON schema
models/          semantic_v1: M1 weights, MiniLM INT8 (not shipped), calibration, MANIFEST.json with sha256
data/            seeds/, sample/, manifest.json, blind/
training/        offline training (not in the image)
tests/           unit, invariants (I1–I14), metamorphic, adversarial, integration, arch, docs
docs/            SPEC, PLAN, ARCHITECTURE, POLICIES, INPUT_FORMAT, BLIND_RESULTS, DEFENSE_PREP, AI_AUDIT_LOG
```
