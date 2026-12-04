# CallGuard

A validation framework that continuously audits autonomous AI voice agents for policy violations and
safety breaches. VIT x Yubi Engineering Campus Challenge, Problem 4.

> **Status: skeleton.** `make run` builds the image and runs a stub pipeline offline. No calls are
> audited yet. See [docs/PLAN.md](docs/PLAN.md) for progress.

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
