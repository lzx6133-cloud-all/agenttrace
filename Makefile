.PHONY: install test lint data report clean all

install:
	python -m pip install -e ".[dev]"

data:
	python scripts/build_annotated.py
	python scripts/build_zh_cases.py
	python scripts/build_traces.py

test:
	python -m pytest

lint:
	python -m ruff check agenttrace scripts tests

report: data
	python -m agenttrace.cli report --traces traces --out reports --dataset data/annotated/seed150.jsonl

eval: data
	python -m agenttrace.cli eval --dataset data/annotated/seed150.jsonl --out reports/metrics.json

all: install data report eval

clean:
	rm -rf reports/*.json reports/*.md .pytest_cache