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

demo:
	@echo "make demo: not implemented until phase P9" >&2; exit 1

bench:
	@echo "make bench: not implemented until phase P8" >&2; exit 1

train:
	@echo "make train: not implemented until phase P7" >&2; exit 1
