.PHONY: setup up corpus eval test lint

setup:            ## install Python deps locally
	uv sync

up:               ## start Postgres + API in Docker
	docker compose up -d --build

corpus:           ## download 3 years of 10-Ks for companies.csv and index them
	docker compose run --rm api tenk download --years 3
	docker compose run --rm api tenk index

eval:             ## score retrievers against eval/golden.yaml
	docker compose run --rm api tenk eval --table retrieval --chunker structured \
		--variant dense --variant dense+filters --variant hybrid+filters --variant hybrid+filters+rerank

test:
	uv run pytest -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests
