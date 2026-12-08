SHELL := /bin/bash
MODEL ?=
PROVIDER ?= gemini
BASE_URL ?=
ARGS ?=
RUN ?= run-09
SPECS ?= 480
SEED ?= 9
FACTORY ?= factory/$(RUN)
PACK ?= $(FACTORY)
PREDICTIONS ?=
OUT ?=

.PHONY: bench pack check test factory grade downloads

# One command a lab runs. Any OpenAI-compatible server works through BASE_URL.
bench:
	@test -n "$(MODEL)" || { echo "usage: make bench MODEL=<model id> [PROVIDER=groq] [BASE_URL=http://host:8000/v1] [ARGS='--samples 1' | ARGS='--sample 6 --samples 1 --baseline' | ARGS='--dry-run']"; exit 1; }
	python3 -m worker.eval.run --provider "$(PROVIDER)" --model "$(MODEL)" $(if $(BASE_URL),--base-url "$(BASE_URL)") $(ARGS)

pack:
	python3 scripts/package.py

# The factory: draw a fresh pack, then write it out as a dataset a lab can score.
# The same seed and spec count give the same pack id and the same images.
factory:
	python3 -m worker.cli build --run-id "$(RUN)" --specs $(SPECS) --seed $(SEED) --out "$(FACTORY)/run.json" --images-dir "$(FACTORY)/runs"
	python3 -m worker.export --bundle "$(FACTORY)/run.json" --out "$(FACTORY)"
	@echo "pack $(RUN): $(FACTORY)/items.jsonl, $(FACTORY)/runs, $(FACTORY)/manifest.json, $(FACTORY)/DATASET_CARD.md"

# Score a file of answers without calling a model: make grade PREDICTIONS=answers.jsonl
grade:
	@test -n "$(PREDICTIONS)" || { echo "usage: make grade PREDICTIONS=<file> [PACK=factory/run-09] [OUT=score.json]"; exit 1; }
	python3 -m worker.grade --bundle "$(PACK)" --predictions "$(PREDICTIONS)" $(if $(OUT),--out "$(OUT)")

# Publish the files the console offers for download: the case list, the manifest of the
# archive, and the card, citation and licence. The 64.6 MiB archive itself stays in dist/.
downloads: pack
	@mkdir -p public/downloads
	cp evals/meter-eval.jsonl public/downloads/meter-eval.jsonl
	cp dist/manifest.json public/downloads/manifest.json
	cp DATASET_CARD.md CITATION.cff LICENSE public/downloads/
	@ls -l public/downloads

check:
	python3 scripts/package.py --check

test:
	python3 -m pytest -q
