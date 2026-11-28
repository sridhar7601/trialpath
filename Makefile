# TrialPath: every command a judge or contributor needs. Run `make help` for the list.

# The Relate release this project is built and tested on (see docs/VERSIONS.md).
RELATE_VERSION := 1.4.0

.DEFAULT_GOAL := help
.PHONY: help setup data parse graph demo web bench check lint types test

help:
	@echo "make setup   install Python and web dependencies, verify the relate CLI"
	@echo "make data    fetch trials and MeSH (cached)"
	@echo "make parse   parse eligibility criteria (uses the cache; a key only for new trials)"
	@echo "make graph   build data/trialpath.rl and the web seed"
	@echo "make demo    CLI demo on 3 sample patients"
	@echo "make web     web dev server"
	@echo "make bench   TREC CT 2022 benchmark -> bench/results.md"
	@echo "make check   lint, types, tests"

setup:
	uv sync
	@if [ -f web/package.json ]; then \
		cd web && npm ci; \
	else \
		echo "web: not yet (P6)"; \
	fi
	@if ! command -v relate >/dev/null 2>&1; then \
		echo "relate CLI not found. Install it with:"; \
		echo "  curl -sSfL https://relatedb.ai/install.sh | bash"; \
		echo "and make sure ~/.local/bin is on your PATH."; \
		exit 1; \
	fi
	@found="$$(relate --version | sed -n 1p)"; \
	echo "$$found"; \
	if [ "$$found" != "Relate v$(RELATE_VERSION)" ]; then \
		echo "note: this project is tested on Relate v$(RELATE_VERSION)."; \
	fi

data:
	uv run python -m pipeline.fetch_trials
	uv run python -m pipeline.fetch_mesh

parse:
	uv run python -m pipeline.parse_criteria
	uv run python -m pipeline.fetch_mesh

graph:
	uv run python -m pipeline.build_graph

# Built from the committed seed when it is missing: no network, no model, no key.
data/trialpath.rl:
	uv run python -m pipeline.build_graph --from-seed

demo: data/trialpath.rl
	uv run trialpath match data/patients/her2_breast.json data/patients/egfr_nsclc.json data/patients/msih_colorectal.json

web:
	@echo "make web: not yet (P6)"

bench:
	@echo "make bench: not yet (P5)"

check: lint types test

lint:
	uv run ruff check .
	uv run ruff format --check .

types:
	uv run mypy

test:
	uv run pytest
