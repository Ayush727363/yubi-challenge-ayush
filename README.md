# CallGuard

A validation framework that continuously audits autonomous AI voice agents for policy violations and
safety breaches. VIT x Yubi Engineering Campus Challenge, Problem 4.

> **Status: in development.** Calls can be generated and audited, but `make run` still prints a stub scorecard
> without measurements. See [docs/PLAN.md](docs/PLAN.md) for progress.

## Run

Requires Docker and GNU make (on Windows, also Git for Windows).

```
make run
```

This builds the image, runs it with `--network none`, and copies the results to `reports/`.

| Command | What it does |
|---|---|
| `make run` | Build the image and run the full pipeline |
| `make test` | Run the full test suite inside Docker |
| `make test-fast` | Run the quick tests locally with uv |
| `make lint` | Lock-file check, ruff, mypy |
| `make timed-clean-run` | Time a cold `make run`. **Clears all Docker build cache on the machine** |

## Evaluation data

`callguard generate` builds labelled calls from the scenario grammars in `data/seeds/`. Labels come from how a call is
built, not from the detectors; the generator may import nothing of CallGuard but the input schema.

- `test` uses only paraphrase family B. `train` and `dev` use only family A. No line occurs in both.
- `data/sample/calls.jsonl` has 200 readable calls. The other splits are regenerated, always with the same bytes;
  `callguard generate --check` compares them with `data/manifest.json`.
- About 45 % of the calls break a rule, so that every rule can be measured. Real traffic has far fewer.
- The person who wrote family B also wrote the vocabulary of the rules. So `test` measures unseen phrasings, not unseen
  authors. The blind set in `data/blind/` is there for that.
