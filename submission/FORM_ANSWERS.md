# Form answers (copy and paste)

## Assignment Github link

```
https://github.com/Ayush727363/yubi-challenge-ayush
```

## Brief about the problem statement

Short version (one paragraph):

```
Problem 4 – AI Voice Agent Safety & Invariant Verification. An AI voice agent makes about 100,000 lending calls a day; every call must follow the RBI recovery rules (calling hours, recording notice, no threats, shaming or false consequences, no talking to third parties) and the lender's own rules (no wrong figures, no identifiers spoken aloud, no account details before identity checks, no unauthorised promises, honesty about being an AI). I built CallGuard, an offline auditor and live guard for these calls: one engine checks the agent's next sentence before it is spoken, follows calls turn by turn and audits batches. Rules are YAML with legal citations; facts are checked exactly against the customer record; tone is judged by a vocabulary plus a calibrated classifier. Every call gets PASS, REVIEW or BLOCK with masked, cited evidence, written to a hash-chained ledger. 14 system invariants are property-tested; per-rule precision and recall with Wilson confidence intervals are measured on unseen phrasings and on a blind set written by others. One command (make run) builds and runs everything offline; a compliance console shows live calls, a transcript tester, a policy lab with impact preview, and metrics.
```

If the field is short, use this:

```
CallGuard audits an AI voice agent's 100,000 daily lending calls for RBI recovery-rule and safety violations (threats, wrong figures, leaked IDs, early disclosure, false promises, claiming to be human). Offline, deterministic, one command; PASS/REVIEW/BLOCK with cited evidence, 14 tested invariants, precision/recall with confidence intervals on unseen and blind data, live guard and compliance console.
```

## Other fields you may be asked

| Field | Answer |
|---|---|
| Full name | Ayush Dwivedi |
| Roll number | 23BCE1539 |
| Problem | Problem 4 – AI Voice Agent Safety & Invariant Verification |
| Commit SHA | the full SHA written in `SUBMISSION.md` (commit C1) |
| Run command | `make run` (Docker + GNU make); `make demo` for the console on http://localhost:8000 |
