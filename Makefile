SHELL := /bin/bash
MODEL ?=
PROVIDER ?= gemini
BASE_URL ?=
ARGS ?=

.PHONY: bench pack check test

# One command a lab runs. Any OpenAI-compatible server works through BASE_URL.
bench:
	@test -n "$(MODEL)" || { echo "usage: make bench MODEL=<model id> [PROVIDER=groq] [BASE_URL=http://host:8000/v1] [ARGS='--samples 1']"; exit 1; }
	python3 -m worker.eval.run --provider "$(PROVIDER)" --model "$(MODEL)" $(if $(BASE_URL),--base-url "$(BASE_URL)") $(ARGS)

pack:
	python3 scripts/package.py

check:
	python3 scripts/package.py --check

test:
	python3 -m pytest -q
