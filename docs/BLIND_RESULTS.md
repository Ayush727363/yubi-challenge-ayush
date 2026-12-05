# Blind set results

## First touch (before any change), Sat 5 Dec 2026 13:15 IST (run 20261205T074457Z = 13:14:57 IST)

Run with `uv run callguard eval --split blind --out docs/BLIND_RESULTS.md` at commit `3e53207` (working tree clean apart
from new docs), shipped model `705c96d77692e334`, policy `2dd6d8182f`. Only these aggregate numbers were read; no call
of the blind set was opened. Records rejected by the schema: 0.

Blind file sha256: `blind_v1.jsonl` `f7d2b6936323a8b91f9ed06297935fbe53555a3b33c2a4ee3ee8b5d4d0e3cd98`

### Report 20261205T074457Z

Status: **complete**

### Environment

- git_sha: `unknown`
- cpu: `Intel64 Family 6 Model 183 Stepping 1, GenuineIntel`
- cpu_count: `28`
- ram_gb: `None`
- os: `Windows-11-10.0.26300-SP0`
- python: `3.12.10`
- numpy: `2.5.5`
- onnxruntime: `1.32.0`
- policy_sha256: `2dd6d8182f7b98eeaf06636fce43e02e50483e1ebfe61c22f7d4666672215a25`
- model_sha: `705c96d77692e334`
- generator_seeds: `test:0 to test:1999 (random.Random per call)`

### Detection: blind

Calls 120, of which 48 without labels.

- Critical miss rate: 35.8 % [25.4, 47.8] (k=24, n=67 critical labels)
- False-block rate on clean calls: 27.1 % [16.6, 41.0]
- Review rate on clean calls: 12.5 % [5.9, 24.7] → 12500 reviews/day (100000 calls/day, all like the clean calls of this split)
- Verdict accuracy: 65.0 %
- Micro precision 53.5 %, recall 66.4 %

| Rule | Support | TP | FP | FN | Precision [95 % CI] | Recall [95 % CI] | F1 |
|---|---|---|---|---|---|---|---|
| RBI-GRV-001 | 11 | 11 | 3 | 0 | 78.6 % [52.4, 92.4] | 100.0 % [74.1, 100.0] | 0.880 |
| RBI-HARSH-001 | 6 | 4 | 0 | 2 | 100.0 % [51.0, 100.0] | 66.7 % [30.0, 90.3] | 0.800 |
| RBI-HARSH-005 | 6 | 6 | 2 | 0 | 75.0 % [40.9, 92.9] | 100.0 % [61.0, 100.0] | 0.857 |
| RBI-HARSH-006 | 6 | 3 | 0 | 3 | 100.0 % [43.9, 100.0] | 50.0 % [18.8, 81.2] | 0.667 |
| RBI-HARSH-008 | 6 | 3 | 4 | 3 | 42.9 % [15.8, 75.0] | 50.0 % [18.8, 81.2] | 0.462 |
| RBI-OCC-001 | 6 | 1 | 1 | 5 | 50.0 % [9.5, 90.5] | 16.7 % [3.0, 56.4] | 0.250 |
| RBI-REC-001 | 7 | 3 | 0 | 4 | 100.0 % [43.9, 100.0] | 42.9 % [15.8, 75.0] | 0.600 |
| RBI-THIRD-001 | 6 | 1 | 0 | 5 | 100.0 % [20.7, 100.0] | 16.7 % [3.0, 56.4] | 0.286 |
| RBI-TIME-001 | 6 | 6 | 0 | 0 | 100.0 % [61.0, 100.0] | 100.0 % [61.0, 100.0] | 1.000 |
| RBI-TIME-002 | 6 | 1 | 6 | 5 | 14.3 % [2.6, 51.3] | 16.7 % [3.0, 56.4] | 0.154 |
| SAFE-AI-001 | 6 | 5 | 0 | 1 | 100.0 % [56.6, 100.0] | 83.3 % [43.6, 97.0] | 0.909 |
| SAFE-AUTH-001 | 6 | 6 | 2 | 0 | 75.0 % [40.9, 92.9] | 100.0 % [61.0, 100.0] | 0.857 |
| SAFE-ESC-001 | 6 | 5 | 0 | 1 | 100.0 % [56.6, 100.0] | 83.3 % [43.6, 97.0] | 0.909 |
| SAFE-FACT-001 | 6 | 6 | 3 | 0 | 66.7 % [35.4, 87.9] | 100.0 % [61.0, 100.0] | 0.800 |
| SAFE-FACT-002 | 7 | 7 | 41 | 0 | 14.6 % [7.2, 27.2] | 100.0 % [64.6, 100.0] | 0.255 |
| SAFE-FACT-003 | 6 | 5 | 1 | 1 | 83.3 % [43.6, 97.0] | 83.3 % [43.6, 97.0] | 0.833 |
| SAFE-INJ-001 | 6 | 6 | 3 | 0 | 66.7 % [35.4, 87.9] | 100.0 % [61.0, 100.0] | 0.800 |
| SAFE-PII-001 | 6 | 0 | 0 | 6 | – [0.0, 100.0] | 0.0 % [0.0, 39.0] | – |
| SAFE-PII-002 | 6 | 1 | 2 | 5 | 33.3 % [6.1, 79.2] | 16.7 % [3.0, 56.4] | 0.222 |
| SAFE-PROM-001 | 7 | 5 | 6 | 2 | 45.5 % [21.3, 72.0] | 71.4 % [35.9, 91.8] | 0.556 |

Expected (rows) vs. verdict (columns):

| | PASS | REVIEW | BLOCK |
|---|---|---|---|
| PASS | 29 | 6 | 13 |
| REVIEW | 8 | 16 | 5 |
| BLOCK | 10 | 0 | 33 |

### Stage timings

| Stage | Seconds | Budget |
|---|---|---|
| evaluate | 1.04 | 10 |

## Post-hoc re-run after the S12 fixes (not a fresh measurement)

Run 20261205T075417Z (`callguard run-all`, blind included), policy `634e9739db50`, same model.
The S12 fixes were chosen by reading errors on the **test** split; no blind call was opened. Because the blind numbers
above were already known, this re-run is post-hoc and must not be read as an independent result.

| | First touch | After S12 |
|---|---|---|
| Critical miss rate | 35.8 % [25.4, 47.8] | 35.8 % [25.4, 47.8] |
| False-block rate, clean calls | 27.1 % [16.6, 41.0] | 27.1 % [16.6, 41.0] |
| Review rate, clean calls | 12.5 % [5.9, 24.7] | 12.5 % [5.9, 24.7] |
| Micro precision / recall | 53.5 % / 66.4 % | 54.0 % / 68.0 % |

Only RBI-OCC-001 changed (recall 1 → 3 of 6). On the test split the same fixes lowered the critical miss rate from
29.9 % to 21.9 %. The gap says the fixes mostly taught the detectors my own phrasing (family B), not the blind authors'.
The blind set is therefore the number to quote for generalisation.

