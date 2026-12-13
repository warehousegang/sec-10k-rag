.PHONY: setup up corpus snapshot eval test lint fmt web web-test web-build dev

setup:            ## install Python and web deps locally
	uv sync
	cd web && npm ci

web:              ## build the demo UI into web/dist (served by the API at /)
	cd web && npm run build

web-build: web    ## same as web (the name the swarm's agents use)

web-test:         ## web unit tests (Vitest, web/src/**/*.test.ts)
	cd web && npm test

dev:              ## API on :8000 and the UI with hot reload on :5173
	uv run uvicorn tenk.api.main:app --reload --port 8000 & cd web && npm run dev

up:               ## start Postgres + API in Docker; the first start restores the prebuilt index
	docker compose up -d --build
	@echo "Demo: http://localhost:8000  (first start: ~1 min to restore the index; docker compose logs -f api)"

corpus:           ## instead of the snapshot: download 3 years of 10-Ks and index them (~70 min)
	docker compose run --rm api tenk download --years 3
	docker compose run --rm api tenk index

snapshot:         ## write the current index as release files (see tenk snapshot --help)
	uv run tenk snapshot --out snapshot

eval:             ## score retrievers against eval/golden.yaml
	docker compose run --rm api tenk eval --table retrieval --chunker structured \
		--variant dense --variant dense+filters --variant hybrid+filters --variant hybrid+filters+rerank

test:
	uv run pytest -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests

fmt:              ## fix import order and formatting
	uv run ruff check --select I --fix src tests && uv run ruff format src tests
