# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Plans

Active plans always go in `docs/plans/` and plans that have been completed `docs/`

## What this is

Routewise is a CS-399 project. It began as a dispatch MVP: orders, auto-assign, a driver app and a fake store. It is being reworked into the **delivery exception-management platform** described in `docs/problem_statement.md`:

- an exception queue ranked by a priority score with explanations
- a case workspace
- customer-service tickets
- customer update drafts
- CSV import of carrier and ticket events
- a manager dashboard

`README.md` describes the product and how to run it. The rework's plan, decisions and build record are in **`docs/exception-management.md`** (completed; read its "Where things stand" section first). Active plans are in `docs/plans/`. `docs/` is git-ignored, so these files exist only locally.

Four parts:

| Folder | What |
|---|---|
| `backend/` | FastAPI API (Python 3.13, uv). Runs locally on SQLite, and on Cloudflare as a Python Worker (Pyodide) with D1 |
| `frontend/` | React + Vite (JavaScript, plain CSS) app for staff (manager, dispatcher, customer service) and drivers |
| `storefront/` | A small fake store website that posts orders to `POST /api/intake/orders`, with a customer picker (`GET /api/intake/customers`) and a delivery deadline |
| `sentiment-service/` | A separate uv project: a small open-source sentiment model (`cardiff`, 8-bit ONNX) behind FastAPI, deployed on Google Cloud Run. `bakeoff/bakeoff.ipynb` documents the model choice |

## Commands

Backend. If `VIRTUAL_ENV` points at another project, `unset VIRTUAL_ENV` first, or uv uses the wrong environment.

```bash
cd backend && uv sync
cd backend && uv run uvicorn app.main:app --reload --app-dir src      # :8000; migrates and seeds an empty DB on start
cd backend && uv run pytest -q                                         # all tests
cd backend && uv run pytest tests/test_seed.py::test_seed_people -q    # one test
cd backend/src && uv run python -m app.seed --reset                    # wipe and reseed (must run from src/)
DATABASE_PATH=/some/scratch.db uv run uvicorn ...                      # use a throwaway DB instead of backend/delivery.db
```

Frontend and storefront:

```bash
cd frontend && npm install && npm run dev        # :5173, proxies /api to :8000
API_PROXY_TARGET=http://localhost:8010 npm run dev   # point the proxy at another backend
cd frontend && npm test                          # vitest + node script tests
cd frontend && npx vitest run src/pages/Queue.test.jsx   # one file
cd frontend && npm run lint && npm run build     # oxlint; build
cd frontend && npm run fetch-model               # one-time download of the in-browser voice model
cd storefront && npm run dev                     # :5174; API_PROXY_TARGET works here too
cd storefront && npm test && npm run lint && npm run build   # node --test (deadline presets); oxlint; build
```

Sentiment service:

```bash
cd sentiment-service && uv sync && uv run python scripts/fetch_models.py
cd sentiment-service && SERVICE_KEY=dev-key uv run uvicorn sentiment_service.app:app --port 8001
cd sentiment-service && uv run pytest
```

Cloudflare: the commands are in `docs/cloudflare-setup.md`. Use `pywrangler` for the Python Worker; it needs uv 0.13.4 or newer.

```bash
cd backend && uv run pywrangler d1 migrations apply routewise --local
cd backend && uv run pywrangler dev --local --persist-to <scratch dir>   # Worker + local D1 without touching .wrangler/
cd backend && uv run pywrangler deploy
cd backend/src && uv run python -m app.seed --sql seed.sql --password <pw> --bcrypt-rounds 4   # seed SQL for D1
```

## Backend architecture

**Layers.** Routers (`app/routers/`) call business logic (`services.py` for dispatch, `app/exceptions/` for cases). Business logic calls `repo.py`, which holds every SQL statement as a named function. Reads return dicts. Writes return `Stmt` objects that aren't run yet. Then `db.py` takes over.

**`db.py` has two backends** with the same four async calls: `all`, `first`, `run` and `batch`.
- SQLite locally, and D1 inside the Worker. `get_db()` picks one per request.
- `config.IN_WORKER` tells the code it's running in Pyodide.
- Everything is `async`, because the D1 binding is.
- Tests are plain functions that go through `tests/sync.py`, which runs the async code for them.

**The write pattern**, needed because D1 has no interactive transactions:
1. Read.
2. Decide in Python.
3. Write **one `db.batch`** that starts with guards (`repo.require_*`).

How the guards work:
- A guard inserts into the always-empty `guard` table only when its condition is false, so the batch rolls back as a whole.
- Database CHECKs, partial unique indexes and triggers in `backend/migrations/` are the second safety net.
- A refused batch raises `ConflictError`, which becomes HTTP 409.

Every case write also:
- starts with `repo.require_exception_version`, as optimistic locking
- sets `version = version + 1`
- writes an `exception_actions` history row in the same batch

A stale version gets a 409 with `code: "version_conflict"`, saying who changed the case and when.

**Migrations** are plain SQL, shared by `Database.migrate()` locally and by wrangler on D1. Both track them in `d1_migrations`.
- Fixed lists (case types, statuses, outcomes, segments) are SQL CHECKs.
- Lists that will grow (event types, action types, rule names) are checked in Python, in `app/exceptions/constants.py`, because changing a CHECK in SQLite means rebuilding the table.
- Bulk inserts use `INSERT ... SELECT FROM json_each(?)` with a single bound JSON parameter, which works on D1.

**`app/exceptions/`:**

| Module | What it holds |
|---|---|
| `detect.py` | The rules that open cases (rules only, no ML) |
| `cases.py` | Opening a case or attaching to the order's open one; there is at most one open case per order, enforced by a unique index |
| `priority.py` | The 100-point score: 80 from rules (deadline, delay, segment, severity) and 20 from stored sentiment (driver message and customer ticket, 10 each). Computed when read |
| `queue.py` | The queue |
| `workspace.py` | The case page and every case write |
| `recommend.py` | The next-action table |
| `timeline.py` | The merged history |
| `analysis.py`, `../sentiment.py` | Sentiment scoring |
| `tickets.py`, `imports.py` | Customer-service tickets and CSV import |

`app/analytics.py` holds the dashboard aggregates.

**Sentiment** is called **after** the case batch commits, never inside it. A failure only marks the field `failed`, so the report itself always succeeds.
- Inside the Worker it uses the platform fetch, because `httpx` fails in Pyodide.
- Locally it uses `httpx`.
- It is off when `SENTIMENT_URL` is unset, and tests force it off (see `tests/conftest.py`).
- Product decision: **no frontier LLM**, only the small open-source model.

**Roles.** The `staff` table holds manager, dispatcher and customer service; drivers are separate. Routes use `require_roles(...)` and `require_staff` from `app/auth/`. The session token holds `role:id`, and the user is looked up again on every request.

**Contract-carrier orders** stay `pending` until `completed`. Auto-assign and the old order board skip them through `repo.FLEET_ORDER`.

**"Today" means US Eastern** (`app/local_time.py`, which writes out the DST rule because Pyodide may lack tzdata). Tests that depend on the time of day have broken before, so build times relative to `now`.

**Seed data.**
- `seed.py`: people and the live orders.
- `seed_data.py`: fixed places, people, texts with precomputed cardiff scores, and the hand-written open cases.
- `seed_history.py`: 30 days of history, generated with `random.Random(399)`, with times relative to now.
- The planted patterns are tested in `tests/test_seed.py`:
  - Keystone Freight / PA-3 damages
  - wrong addresses in Elizabeth on NJ-7
  - Tri-State missed pickups on Friday afternoons
- No Faker in the Worker: "Reset Seed Data" runs there.

**Test fixtures:**
- `empty_db`: migrated, no data (but `route_cities`, which migration 0007 fills).
- `people_db`: people only.
- `fleet_db`: people plus customers, carriers and routes, no orders. The intake turns down a city that isn't in `route_cities`, so test orders use served cities (`tests/helpers.order_fields` uses Newark).
- `db`: fully seeded.
- `tests/helpers.live_counts` counts only the live demo orders, not the history.

## Frontend architecture

- **Routing:** `src/roles.js` decides each role's home: staff go to `/queue`, drivers to `/driver`, and the manager also gets `/orders` (the old board).
- **Data:** screens poll the API every 3 s (`usePolling.js`). `src/api.js` wraps fetch.
- **Vocabulary:** case labels mirror `backend/src/app/exceptions/constants.py`, in `src/cases/`.
- **Voice input:** Moonshine tiny via Transformers.js, in `src/voice/`. It runs on the device and is optional when the model hasn't been downloaded.
- **Tests:** vitest. A file that needs a DOM starts with `// @vitest-environment jsdom`.

## Secrets

- `sentiment-service/.env`, `backend/.env` and `backend/.dev.vars` (all git-ignored) hold the sentiment service URL and shared key.
- Never print the key.
- Copy values between these files with a script, not by echoing them.
