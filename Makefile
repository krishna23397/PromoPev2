# make help    lists the targets. Every target runs inside the repo's .venv via uv.
# Settings in .env (copy .env.example) are passed to every target.
-include .env
export

SEED ?= 42
OUT ?= data/out
DATA_DIR ?= data/out
SAMPLE := examples/sample_reviews
SAMPLE_DATA_DIR ?= $(SAMPLE)/data/out

.PHONY: help setup check format data clumsy real-business silos ingest eval demo ui benchmark method-examples quality rules sample-data sample-eval sample-demo clean

help:
	@echo "make setup         create .venv and install everything (uv)"
	@echo "make check         format check, lint, types, tests (run before you push)"
	@echo "make format        apply ruff formatting and safe lint fixes"
	@echo "make data SEED=42 OUT=data/out   run data/generate.py (key goes to OUT/_key/)"
	@echo "make clumsy                      garble references and rep notes of data/out -> data/clumsy"
	@echo "make real-business               one demo folder: clean + clumsy + review faults -> data/real_business"
	@echo "make silos                       data/out as raw ERP, finance, field app and DMS exports -> data/silos"
	@echo "make ingest RAW=data/silos       standardize raw exports -> data/standardized (+ standardize_report.json)"
	@echo "make eval DATA_DIR=data/out      unattended run -> research/results.json + scorecard.md"
	@echo "make demo DATA_DIR=data/out      run usecase/usecase.yaml as a dry run"
	@echo "make ui DATA_DIR=data/out       open the local desk at http://127.0.0.1:8765"
	@echo "make benchmark DATA_DIR=data/out [WITH_MODEL=1]   exact vs fuzzy vs llm -> research/benchmark.md"
	@echo "make method-examples            why literal, normalized, fuzzy and the model fail -> research/method_examples.md"
	@echo "make quality DATA_DIR=data/out  data-quality scan, per file, with impact"
	@echo "make rules                      show usecase/rules.yaml as the system reads it"
	@echo "make sample-data | sample-eval | sample-demo   the same for the worked sample"

setup:
	uv sync --all-extras

# Tests never call a real model: MODEL_PROVIDER is cleared for pytest.
check:
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy
	MODEL_PROVIDER= uv run pytest

format:
	uv run ruff format .
	uv run ruff check --fix .

data:
	uv run python data/generate.py --seed $(SEED) --out $(OUT)

# Clumsy mode: harder references and rep notes on top of data/out (settings: data/generator.yaml clumsy:).
clumsy:
	uv run python data/clumsy.py --src data/out --out data/clumsy

# Demo folder with every kind of data: normal lines, clumsy references, and four faults for Review data.
real-business:
	uv run python data/real_business.py --src data/out --out data/real_business

# Raw silos: the same data as the ERP, finance, field app and distributors export it.
silos:
	uv run python data/silos.py --src data/out --out data/silos

RAW ?= data/silos
ingest:
	uv run python -m shelfguard.ingest --raw $(RAW) --out data/standardized

eval:
	uv run python -m research.eval --data-dir $(DATA_DIR)

# Applies usecase/rules.yaml on top of the manifests (GATE=on to hold bad data).
demo:
	uv run python -m shelfguard.run --data-dir $(DATA_DIR) $(if $(GATE),--gate $(GATE),)

ui:
	uv run python demo/server.py --data-dir $(DATA_DIR)

benchmark:
	uv run python -m research.benchmark --data-dir $(DATA_DIR) $(if $(WITH_MODEL),--with-model,)

# No model is called: the model's failures come from the recorded runs in research/misses/.
method-examples:
	uv run python -m research.method_examples --clean data/out --clumsy data/clumsy

quality:
	uv run python -c "from pathlib import Path; from shelfguard.quality import scan, summarise; [print(f\"{r['severity']:5} {r['count']:3}  {r['file']:16} {r['kind']}: {r['impact']}\") for r in summarise(scan(Path('$(DATA_DIR)'), Path('.')))]"

rules:
	uv run python -m shelfguard.rules_config show

sample-data:
	uv run python $(SAMPLE)/data/generate.py --seed $(SEED) --out $(SAMPLE_DATA_DIR)

sample-eval:
	uv run python -m examples.sample_reviews.research.eval --data-dir $(SAMPLE_DATA_DIR)

sample-demo:
	uv run python -m usecase.run $(SAMPLE)/usecase.yaml --dry-run --data-dir $(SAMPLE_DATA_DIR)

clean:
	rm -rf runs outbox $(SAMPLE)/outbox .mypy_cache .ruff_cache .pytest_cache
