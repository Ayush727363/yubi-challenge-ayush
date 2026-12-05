# Demo script for the interview (about 8 minutes)

Have two terminals open in the repository and the browser ready. Rehearse twice.

1. **One command (1 min).** `make run`. While it runs: "Docker, pinned by lock file and image digest, no network.
   It generates 2,000 unseen calls, audits them on all cores, evaluates them and the blind set, runs the 140
   invariant tests, benchmarks, and writes a hash-chained ledger." Point at the scorecard: critical miss rate and
   false blocks with 95 % intervals, test against blind.
2. **Console (1 min).** `make demo`, open http://localhost:8000. Let the guided tour show the four views, or skip it.
3. **Transcript tester (2 min).** "English call with a threat" → BLOCK, the phrase underlined, rule RBI-HARSH-005 with
   its RBI citation. Then "Hinglish call with a wrong rate": the rate is checked against the customer record, not
   guessed. Then "Authorised late-fee waiver" → PASS: look-alikes do not fire.
4. **Live wall (1 min).** 50 calls, 50× speed, Start calls. Lamps change as each turn is decided; select a red line,
   follow its case file. Mention the p99 decision time shown in the counters.
5. **Change a constraint live (2 min).** Policy lab → `thresholds.yaml` → `medium_review_count: 1` → Preview impact
   (5 of 200 calls move PASS→REVIEW) → Apply policy → the policy version in the top strip changes. Other twists
   with exact edits: `docs/DEFENSE_PREP.md`.
6. **Honesty (1 min).** Metrics → switch to Blind set. "This is the number to trust: other authors, never opened.
   Test is better because I wrote both the test phrasing and the vocabulary." Mention the classifier result.

If something breaks: `callguard audit --input data/sample/calls.jsonl --out /tmp/r.jsonl` and
`callguard guard --state call.json --text "..."` show the same engine from the command line.
