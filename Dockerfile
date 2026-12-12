# Stage 1: the demo UI (React + Vite) as static files.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

# Stage 2: the API, which also serves the built UI at /.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY companies.csv ./
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH"
# Bake the embedding and reranker models into the image so containers start without a download.
RUN python -c "from tenk.embed import _model; _model(); \
from tenk.retrieval.pipeline import _cross_encoder, RERANKERS; _cross_encoder(RERANKERS['minilm'])"
COPY --from=web /web/dist ./web/dist
EXPOSE 8000
CMD ["uvicorn", "tenk.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
