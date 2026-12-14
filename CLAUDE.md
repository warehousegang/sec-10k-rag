# sec-10k-rag: Claude Code rules

`CLAUDE.md` and `AGENTS.md` hold the same rules. Agents read whichever one their tool loads.

## Stack

- Python 3.12 with uv: FastAPI API in `src/tenk/api/`, retrieval in `src/tenk/retrieval/`, answers in
  `src/tenk/answer.py`, Claude calls through `src/tenk/llm.py`, the demo's spend guard in `src/tenk/guard.py`.
- Postgres 16 with pgvector (only for the real index; unit tests never need it).
- Demo UI: React 19 + Vite + TypeScript in `web/`.
- Tests: pytest in `tests/`, Vitest in `web/src/**/*.test.ts`. Lint: ruff.
- Deploy: Railway builds the `Dockerfile` from `main`, after CI passes.
- The nightly swarm lives in `factory/` and `.github/workflows/`. It picks Linear tickets labelled
  `agent-ready-10k`. When the review blocks an agent PR, `autofix.yml` sends its must-fix findings back to an
  agent on the same branch, up to 2 rounds, then labels the PR and ticket `needs-human`.

## Commands

| Command | What it does |
| --- | --- |
| `make fmt` | Fix import order and formatting (ruff) |
| `make lint` | `ruff check` and `ruff format --check` on `src` and `tests` |
| `make test` | pytest (no database, no network) |
| `make web-test` | Vitest for `web/src/**/*.test.ts` |
| `make web-build` | Type-check and build the UI into `web/dist` |

Full check before a PR: `make lint && make test && make web-test && make web-build`

## Rules

1. Keep PRs small: one ticket per PR.
2. A PR may change at most 400 code lines (additions + deletions). Tests (`*.test.*`, `*.spec.*`, `tests/**`), lock files (`package-lock.json`, `uv.lock`) and recorded eval output (`eval/results/**`) are not counted. `factory/pr-size.ts` computes the number. Split work that is bigger.
3. Never edit a test's expected value to make it pass. If a test looks wrong, stop and ask a human.
4. Never touch the protected paths. Humans own them, and a PR that changes one always waits for a human merge:
   `CLAUDE.md` and `AGENTS.md` (anywhere, any case); anything under `.github/`, `factory/`, `scripts/`, `eval/`,
   `src/tenk/retrieval/`, `src/tenk/ingest/` or `src/tenk/eval/`; `docs/review-checklist.md`,
   `src/tenk/answer.py`, `src/tenk/guard.py`, `src/tenk/llm.py`, `src/tenk/schema.sql`, `Makefile`, `Dockerfile`,
   `.dockerignore`, `docker-compose.yml`, `railway.json`, `pyproject.toml`, `uv.lock`, `web/package.json`,
   `web/package-lock.json`, `web/vite.config.ts`, `web/vitest.config.ts` and `web/tsconfig.json`.
   `factory/protected-paths.ts` is the source of truth for this list.
5. Only change files inside the ticket's allowed paths.
6. No secrets in code. Config comes from environment variables. See `.env.example`.
7. Write the failing test first, then the code.
8. Fill in the task contract in the PR, with evidence for each acceptance item.
9. Tests never call the live Claude or OpenAI APIs, the network or the database. Replace them with fakes
   (monkeypatch `_retrieve`, `Answerer`, `httpx.MockTransport`, a fake `fetch`).
10. Keep the public demo's limits. Never raise or remove an existing default in `src/tenk/config.py`
    (`daily_budget_usd`, rate limits, concurrency), and never add a code path that spends API money without
    going through the existing budget or a cap the ticket names.
11. No new dependencies (Python or npm). Use what is already in `pyproject.toml` and `web/package.json`.
