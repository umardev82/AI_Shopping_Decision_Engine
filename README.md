# AI Shopping Decision Engine

Describe a fashion item in English or Roman Urdu. The app checks product pages, keeps the source of every fact, and ranks the results by personal match, quality evidence and value. Built from the Developer Build Specification v1.0.

- **Backend:** Python, FastAPI, SQLAlchemy, PostgreSQL, Redis, Celery ([backend/](backend/))
- **Frontend:** React, TypeScript, Vite ([frontend/](frontend/))

## Run on this Windows computer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

The script opens four windows: API, Celery worker, Celery beat and web app. Redis runs in Docker Desktop on port 6380, which the script starts if needed.

Then open http://localhost:5173. The database runs from `.pgdata` on port 5433 and does not touch any other PostgreSQL install. It accepts local connections without a password, so it is for development only.

The team dashboard is at http://localhost:5173/insights. Its token is `ADMIN_TOKEN` in `backend/.env`.

## Set up on a new computer

You need Python 3.11+, Node 22+, PostgreSQL 15+ with an empty database, and Redis 7 (`docker compose -f docker-compose.dev.yml up -d`, or your own through `REDIS_URL`).

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt    # Linux/macOS: .venv/bin/pip
# create backend/.env with DATABASE_URL, REDIS_URL, SECRET_KEY, ADMIN_TOKEN and DATA_MODE (all settings: app/core/config.py)
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m uvicorn app.main:app --port 8000
# in two more terminals, also in backend/:
.venv/Scripts/python -m celery -A app.workers.celery_app worker --pool=threads --concurrency=4
.venv/Scripts/python -m celery -A app.workers.celery_app beat

cd ../frontend
npm install --legacy-peer-deps
npm run dev
```

Or use Docker: create `.env` next to `docker-compose.yml` with `POSTGRES_PASSWORD`, `SECRET_KEY` and `ADMIN_TOKEN`, run `docker compose up --build`, and open http://localhost:8080. For production, also set `ENVIRONMENT=production` and put HTTPS in front. In production the visitor cookie is sent over HTTPS only.

## Demo and live data

`DATA_MODE` in `backend/.env`:

- **`demo`** (used when `DATA_MODE` is not set): fictional retailers, labelled as demo on every page. Their pages go through the same extraction, checks and ranking as real ones.
- **`live`**: real retailers. Turn on at least one source:

| Setting | What it does |
|---|---|
| `SERPAPI_API_KEY` | Google results. Best first choice: if a shop's page cannot be read, its Google listing is used and labelled. Google Shopping does not cover Pakistan, so Pakistan uses Google Search limited to product pages (3 calls per search). UAE uses Google Shopping (`SERPAPI_MAX_PRODUCTS` + 1 calls, default 6). |
| `TAVILY_API_KEY` | Web search, 3 to 6 credits per search |
| Approved retailers | Indexes a Shopify shop's public product feed. No key needed. |
| `FIRECRAWL_API_KEY` | Reads pages that need JavaScript |
| `OPENAI_API_KEY` | AI request parsing, reading product text, one-line summaries. Models: `MODEL_INTENT`, `MODEL_EXTRACT`, `MODEL_EXPLAIN`. Without it, rules are used. |
| `TRYON_PROVIDER=google` | Google Virtual Try-On. Also needs `GOOGLE_CLOUD_PROJECT` and Google credentials on the server. Default is a labelled drawing. |

After changing `.env`, run `python -m app.cli check` in `backend/`. It tests every key with a free account call. Then restart the API and the worker.

Real retailers start as `review` and are not indexed. Read a retailer's terms first, then approve it in the dashboard, or run `python -m app.cli approve <domain>`. The fetcher identifies itself, follows robots.txt, waits between requests and stops when a shop says it is asking too often.

## How a search works

1. `services/intent`: words to a validated request. At most one question at a time.
2. `services/search`: 3 to 6 queries, all sources, duplicates removed.
3. `services/extraction`: product data (JSON-LD), then page preview data, visible text, Firecrawl, and AI last. An AI value is kept only if its quote is really on the page.
4. `services/normalization`: price, currency, size, color, stock. A bare `$` is never turned into a currency.
5. `services/ranking`: fixed rules. Missing facts are left out of scores and lower the confidence.
6. `services/explain`: reasons come from stored evidence. An AI summary with an unsupported number is thrown away.

## Background jobs

- **Celery worker** runs searches, try-ons and shop indexing. Use `--pool=threads`: jobs in one process share one event loop.
- **Celery beat** deletes expired photos, finds lost jobs and re-indexes approved shops. Run exactly one.
- **Redis** is the Celery broker and holds the cache, the rate limits and the shared wait between requests to a shop.
- **PostgreSQL** records each job in the `jobs` table, in the same transaction as its search. If Redis is down when a job is created, beat sends it again within about two minutes.

`GET /api/health` reports the database, Redis and the workers.

API docs: http://localhost:8000/docs. After changing `app/schemas`, run `python -m app.cli openapi > ../frontend/openapi.json`, then `npm run types` in `frontend`.

## Tests

```bash
cd backend
python -m pytest tests/unit                # no database
python -m pytest tests/integration         # resets the shopping_test database and Redis database 15
python -m evals.run_intent                 # 100 prompts; add --ai for the OpenAI parser (paid)
python -m ruff check .

cd ../frontend
npm test && npm run lint && npm run build
```

The expected answers in `evals/intent_100.tsv` were written together with the rules, so the score shows regressions, not real-world accuracy. Have a person review them and add real user prompts.

## Choices that differ from the spec's suggestions

| Spec suggests | Here | Why |
|---|---|---|
| Next.js, Tailwind, shadcn | React with Vite and plain CSS | React was requested; fewer parts |
| GPT with Claude as fallback | OpenAI GPT only, with rules as fallback | The `LLM` interface in `services/llm.py` allows another provider |
| AI-written review summaries and explanations | Rules, plus an optional checked summary | Cannot invent facts |

## Known limits

- Live search, the AI parser and Google try-on have not been run with real keys. Their request formats follow the providers' documentation, and search responses are tested with mocks.
- Two real shops answered "too many requests" to the bot during development. Get permission or use Tavily or SerpApi before relying on the shop index.
- The rule parser does not understand "not black" or "no leather". Use the AI parser for that.
- There are no accounts. A visitor is a signed cookie, so clearing cookies loses the profile.
- Currency conversion is approximate, and is used for budgets and ranking only. The retailer's own price is always shown.
- Before launch: privacy policy, retailer and provider terms, HTTPS, error monitoring, database backups.

## Deploy to a Google Cloud server

```powershell
gcloud auth login
powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1 -Project YOUR_PROJECT_ID
```

Step-by-step guide (Roman Urdu), deploying from GitHub: [DEPLOY_GCP.md](DEPLOY_GCP.md).

The script opens ports 80 and 443 for that server, copies the app and the API keys from `backend/.env`, installs Docker, and starts everything with HTTPS. Without `-Site your.domain` it uses a free `sslip.io` name made from the server's IP. Run it again to publish a change; data and secrets on the server are kept. The admin token is in `~/shopping/.env` on the server.
