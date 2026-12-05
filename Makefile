# Thin wrapper: real logic lives in scripts/ and the callguard CLI. Relative paths only.

ifeq ($(OS),Windows_NT)
# Native make defaults to cmd.exe, and `bash` on PATH may be the WSL stub, so locate the Git Bash
# that belongs to the installed Git. Override with `make GIT_BASH=...` if needed.
GIT_BASH ?= $(shell git --exec-path)/../../../bin/bash.exe
SHELL := $(GIT_BASH)
else
SHELL := bash
endif
.SHELLFLAGS := -ec

# When SHELL cannot be found, make on Windows silently uses another shell. Stop instead.
ifeq ($(findstring bash,$(SHELL)),)
$(error bash not found. On Windows install Git for Windows or set GIT_BASH=<path to bash.exe>)
endif

# Call scripts through $(SHELL): make runs a plain `bash x.sh` line directly, bypassing SHELL.
BASH_RUN := "$(SHELL)"

.DEFAULT_GOAL := run
.PHONY: run test test-fast lint timed-clean-run demo bench train

# make run INPUT=path/to/calls.jsonl audits your own file (JSONL or plain text) instead.
run:
	@INPUT="$(INPUT)" $(BASH_RUN) scripts/run.sh

test:
	docker build -t callguard .
	docker run --rm --network none callguard pytest -n auto

test-fast:
	uv run pytest -m "not slow" -n auto

lint:
	uv lock --check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

# Clears ALL Docker build cache on this machine; asks first unless CONFIRM=yes.
timed-clean-run:
	@$(BASH_RUN) scripts/timed_clean_run.sh

# Compliance Console on http://localhost:8000 (Ctrl+C stops it). The container publishes one port.
demo:
	docker build -t callguard .
	docker rm -f cg-demo >/dev/null 2>&1 || true
	docker run --rm --name cg-demo -p 8000:8000 callguard uvicorn callguard.api.app:main_app --factory --host 0.0.0.0 --port 8000

# Longer benchmark inside the image (offline): 1 vs N workers, latency, live simulation.
bench:
	docker build -t callguard .
	docker rm -f cg-bench >/dev/null 2>&1 || true
	docker run --name cg-bench --network none callguard callguard bench --out reports/bench.json
	docker cp cg-bench:/app/reports/bench.json reports/bench.json
	docker rm -f cg-bench >/dev/null

# Offline: needs the training dependency group and, once, the network for MiniLM.
train:
	uv run --group training python training/train_semantic.py
