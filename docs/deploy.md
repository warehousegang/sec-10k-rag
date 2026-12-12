# Deploying the demo on Railway

About 15 minutes, all in web dashboards. The app builds from this repo's `Dockerfile`
(settings in `railway.json`) and restores the prebuilt index on its first start.

## 0. Once: publish the prebuilt index

`tenk bootstrap` downloads the index from a GitHub release, so the repository must be public.

1. Build the files with `make snapshot` (or use an existing copy): `manifest.json`,
   `documents.copy.gz`, `chunks_structured.copy.gz`, `index_state.copy.gz`, `bm25.tgz`,
   `llm_cache.sqlite`.
2. On GitHub: **Releases → Draft a new release**. Tag `index-2026-12-12` (create it on
   publish), title "Prebuilt index", drag in the six files, **Publish release**.
3. The download URL is `https://github.com/<owner>/sec-10k-rag/releases/download/index-2026-12-12`.

## 1. Spend limits first

* **Railway**: Hobby plan, then [Workspace usage](https://railway.com/workspace/usage) →
  **Set Usage Limits** → hard limit (we use $25).
* **Anthropic**: a separate Console workspace for the demo with a monthly spend limit, and an
  API key created in that workspace. The app's own daily budget (`DAILY_BUDGET_USD`, $2)
  sits in front of it.

## 2. Database

Use the official pgvector image rather than a community template (verified with this app,
Postgres 18):

1. New project → **+ New → Docker Image** → `pgvector/pgvector:pg18`. Rename the service
   to `pgvector`.
2. Its **Variables**:

   | Name | Value |
   |---|---|
   | `POSTGRES_USER` | `postgres` |
   | `POSTGRES_DB` | `railway` |
   | `POSTGRES_PASSWORD` | letters and digits only (it goes into a URL), e.g. `${{secret(32)}}` |
   | `PGDATA` | `/var/lib/postgresql/data/pgdata` |

3. Attach a volume at `/var/lib/postgresql/data`. `PGDATA` points one level down because a
   fresh volume isn't empty (it has `lost+found`), which Postgres refuses to initialise into.
4. Don't give it a public domain: the app reaches it over Railway's private network. No
   `sslmode` is needed there. The `vector` extension is created by the app on first boot.

## 3. App

1. In the same project: **+ New → GitHub Repo → sec-10k-rag**. (If the repo isn't listed,
   grant Railway's GitHub App access to it.)
2. The service's **Variables** tab:

   | Name | Value |
   |---|---|
   | `DATABASE_URL` | `postgresql://postgres:${{pgvector.POSTGRES_PASSWORD}}@${{pgvector.RAILWAY_PRIVATE_DOMAIN}}:5432/railway` |
   | `TENK_ANTHROPIC_API_KEY` | the demo workspace's key |
   | `SNAPSHOT_URL` | the release URL from step 0 |
   | `CLIENT_IP_HEADER` | `X-Real-IP` |

3. Right-click the service → **Attach volume**, mount path `/app/data`. This keeps the
   spend ledger and the answer cache across deploys.
4. **Settings → Networking → Generate Domain**.

The first deploy builds the image (~5 min), then restores the index (~1 min) before the
health check at `/api/health` passes. Later deploys skip the restore. If the very first
start can't reach the database (private networking can take a moment), the restart policy
in `railway.json` retries it.

## Checking it

* `https://<domain>/api/stats`: today's spend against the budget, questions, latency.
* The service's **Logs**: one `tenk.queries` JSON line per question with cost and timings.
