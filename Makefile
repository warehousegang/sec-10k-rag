.PHONY: setup up corpus eval test lint web dev

setup:            ## install Python and web deps locally
	uv sync
	cd web && npm ci

web:              ## build the demo UI into web/dist (served by the API at /)
	cd web && npm run build

dev:              ## API on :8000 and the UI with hot reload on :5173
	uv run uvicorn tenk.api.main:app --reload --port 8000 & cd web && npm run dev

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
