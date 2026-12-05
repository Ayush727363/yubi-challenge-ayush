# Architecture

CallGuard audits calls made by an AI voice agent. It does not build the agent. One engine serves three
uses: a **live guard** that checks the agent's next sentence before it is spoken, a **streaming audit**
that follows a call turn by turn, and a **batch audit**, which replays the stream.

```mermaid
flowchart LR
  subgraph Input
    T[Transcript turns<br/>ASR text, speaker, times] --> IO
    R[Customer record<br/>loan, offers, verification] --> IO
    E[Platform events] --> IO
  end
  IO[io.py<br/>tolerant loading<br/>rejects with reasons] --> N[normalize/<br/>numbers, dates, fillers<br/>offset map]
  N --> X[extract/<br/>quantities, bindings,<br/>PII, signals, identity]
  X --> S[engine/state.py<br/>immutable CallState<br/>auth, signals, speeches]
  P[policies/*.yaml<br/>rules, vocabulary,<br/>thresholds] --> D
  S --> D[detectors/<br/>one function per<br/>detector type]
  M[semantic/<br/>vocabulary + M1 + M2<br/>calibrated] --> D
  D --> V[engine/verdict.py<br/>severity lattice, join,<br/>risk score]
  V --> O1[Verdict JSON<br/>masked evidence]
  V --> O2[ledger/<br/>hash chain, SQLite WAL]
  V --> O3[api/<br/>REST, WebSocket,<br/>console]
```

## Execution flow of one turn

1. `StreamingAuditor.on_turn(turn)` normalizes the text once (lowercase, fillers removed, number words
   to digits) and keeps an offset map back to the original characters.
2. Extraction finds quantities, binds them to record fields by cue words, finds identifiers and
   customer signals (stop request, hardship, third party, injection attempt).
3. The new `CallState` is derived from the old one; states are immutable, so a detector cannot change
   what another one sees, and a guard preview leaves the call untouched.
4. Every rule in force for the call's date and campaign runs its detector:
   `(CallContext, PolicyRule) -> list[Finding]`. Rules are YAML; detectors are generic per type.
   A detector exception becomes a `SYS-DEGRADED` finding, so the call cannot pass (fail closed).
5. The verdict is the join of the findings in the lattice PASS < REVIEW < BLOCK; the risk score is
   `100 × (1 − Π(1 − wᵢ·cᵢ))` over findings, computed with exact fractions so it never decreases
   when a finding is added.
6. At the end of the call, call-scope duties (grievance contact, escalation) are judged in `finalize()`.

## Key design decisions

| Decision | Why |
|---|---|
| Deterministic rules first, a calibrated classifier second | Facts (rates, amounts, identifiers, order of events) are checked exactly and explainably; only tone and intent need a model |
| Rules are data (`policies/*.yaml`), detectors are code | A compliance officer can change a rule, preview its impact on 200 calls and apply it without a deploy |
| One engine for live, streaming and batch | Stream/batch parity is an invariant (I6) instead of a hope |
| Immutable call state | Isolation of concurrent calls (I11) and side-effect-free guard previews |
| Evidence masked when the finding is built | No later output path can forget masking (I8) |
| Calibrated probabilities, thresholds chosen on dev | The review threshold follows a review budget (≤ 2 % of clean calls), the block threshold a precision target (≥ 0.95) |
| Generator independent of detectors | Labels come from how a call was built; an architecture test enforces that the generator imports nothing but the schema |
| Process pool sharded by call id | A call is never split, so parallelism changes nothing (I1, I11) |
| Hash-chained ledger with hourly Merkle roots | Changes, deletions and reordering break the chain; truncation is caught against published anchors (I9) |

## Scaling to 10×

The load model (SPEC §1): 100,000 calls a day of about 18 turns in an 11-hour window is about 45 turns/s
on average and 135 turns/s at a 3× peak; 10× stress is about 1,350 turns/s. Measured capacity is in
`reports/report.json` (performance section) and in `make bench`.

| Bottleneck at 10× | Remedy |
|---|---|
| CPU per turn (normalization, MiniLM) | Processes scale with cores; the deterministic tier alone is about 1 ms per turn. M2 can be dropped to M0+M1 when the budget is tight; the selection rule already includes latency |
| One SQLite writer for the ledger | One ledger per shard with its own chain, anchored together by a Merkle root of shard heads; or an append-only log service |
| One process per live guard | Stateless guard behind a load balancer; call state is rebuilt from the transcript, or kept in the shard that owns the call id |
| Hot reload in memory | Policy versions in a store keyed by sha; every verdict already names the policy sha it used |
| Report and evaluation | Offline, on samples: evaluation does not need to see every call |

## Repository map

See the README for the full map. Runtime code is `src/callguard/`; offline training is `training/`
(never in the image); data and seeds are `data/`; trained models with their manifest are
`models/semantic_v1/`.
