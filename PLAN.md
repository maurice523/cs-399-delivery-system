# Package Tracking MVP — Plan

Status: **MVP built** (steps 0 to 8 done; run steps are in [README.md](README.md)) · Last updated: 2026-11-03

This file is the **app overview**: what exists, how it fits together and the decisions behind it. Each new feature gets its own short plan in [docs/plans/](docs/plans/) (see [Feature plans](#feature-plans)).

## Goal

A working MVP that shows orders moving from intake to delivery, used by two actors:

- **Manager (Jamal):** watches the pending and under-review orders and can step in on assignments.
- **Drivers (4):** see the orders assigned to them, start a delivery, and report whether each one succeeded.

New orders come from a separate **fake store website**. It stands in for a real shop sending orders, and it can only do one thing: send a new order to a single API endpoint.

It runs **locally first**. Later it moves to **Cloudflare** (see [Future: Cloudflare deployment](#future-cloudflare-deployment)), and the local version is built so that move is mostly swapping adapters, not rewriting.

## Decisions so far

| # | Topic | Decision |
|---|---|---|
| 1 | Assignment | **Automatic.** The manager can override it: reassign or unassign any pending or assigned order. |
| 2 | Driver "free" rule | A driver is free when they are **not out on a delivery** and have **fewer than 3 assigned orders**. When one becomes free, the next pending order goes to them immediately. |
| 3 | Seed state | 4 drivers × 3 orders = **12 assigned, 8 pending, 0 under review** on first load. |
| 4 | Under review | The manager reviews the order and can **return it to pending**, which puts it back into the auto-assign rules. |
| 5 | Run target | **Local now. Cloudflare later:** Pages for the frontend, D1 for the database, Access for login. |
| 6 | Login | Users are **identified by email**. Locally they sign in with email + demo password; on Cloudflare, Access handles sign-in. The **backend enforces permissions** either way. |
| 7 | Frontend and backend | **Deployed separately.** The frontend is a static build; the backend is an API only. |
| 8 | Order input | A **separate fake store website** (`storefront/`) with one form that asks for every order field and posts to **one endpoint**, `POST /api/intake/orders`. It needs no login. The manager app has no order-creation screen. |
| 9 | Voice message (planned) | A driver can record the reason for a failed delivery and have it turned into text, using a small speech model in the browser. Details in [docs/plans/voice-message.md](docs/plans/voice-message.md). |

## Repo setup

- **Root:** a git repo on `main`, with no commits yet.
- **`backend/`:** a **uv** project (Python 3.13, set in `.python-version`).
  - Dependencies are added with `uv add` and recorded in `pyproject.toml` and `uv.lock`.
  - Commands are run with `uv run`.
  - The placeholder `main.py` that `uv init` created will be replaced by the `app/` package.
- **`frontend/`:** a **React app made with Vite** (JavaScript), using npm, for the manager and drivers. The folder is still empty, so step 0 creates it with `npm create vite@latest . -- --template react`.
- **`storefront/`:** a second, small Vite React app for the fake store website, created the same way in step 0.
- **Root `.gitignore`:** covers `.venv/`, `__pycache__/`, `*.db`, `.env`, `.dev.vars`, `.wrangler/`, `node_modules/` and `frontend/dist/`.

## Stack

- **Backend:** Python 3.13 (uv), FastAPI, Pydantic, Python's built-in `sqlite3` with **plain SQL**, pytest
- **Database:** SQLite locally; the schema lives in plain `.sql` migration files that Cloudflare D1 can apply without changes
- **Auth (local):** email + password checked against a bcrypt hash; a signed token in an httpOnly cookie
- **Frontend:** React (Vite, npm), React Router, plain CSS; views refresh themselves every 3 seconds
- **Storefront:** React (Vite, npm), a single page with no router and no login

## Order lifecycle

```
             auto/manual assign        driver starts          driver reports
  pending ───────────────────────▶ assigned ─────────▶ out-for-delivery ──┬─▶ completed
     ▲   ◀───── manager unassigns ─────┘                                  │
     │                                                                    └─▶ under-review
     └────────────────────────── manager returns to pending ──────────────────────┘
```

All status changes go through one module (`services.py`). Any other move is refused with HTTP 409.

### Auto-assign rules

1. **When it runs:**
   - a new order is created
   - a driver reports a delivery (it only assigns to drivers who are free, so nothing changes until their whole run is reported)
   - the manager reassigns an order (the driver it left now has room)
   - the manager returns an under-review order to pending
   - the manager clicks "Auto-assign"
   - **not** when the manager unassigns an order: otherwise it would go straight back to the same driver. An unassigned order is a manager's hold. It stays pending until Jamal assigns it, clicks "Auto-assign", or a later event above picks it up as the oldest pending order.
2. **Which orders go first:** the oldest pending order.
3. **Which driver gets it:** among free drivers, the one with the fewest assigned orders; ties go to the lowest driver id.
4. **Repeat** until there are no pending orders or no free drivers.

"Start delivery" takes **all** of the driver's assigned orders. While those orders are out, the driver gets nothing new. When the last one is reported, the driver is free again and gets up to 3 new orders.

### How each action writes to the database (works on both SQLite and D1)

Every action works in three steps:

1. **Read** what it needs from the database.
2. **Decide** the changes in Python.
3. **Write** all of the changes as one batch of SQL statements, applied together or not at all.

Each batch starts with **guards**: statements that check what we read is still true (the order still has that status, the driver is still free). They write into a table that must stay empty (`guard`, migration `0002_guard.sql`) and fail its CHECK when the condition is false, which rolls the whole batch back. The database triggers from step 1 are a second safety net. If two people click at the same moment, the second click gets a 409 error instead of the order being assigned twice. D1 doesn't support long-running transactions, only batches, so following this pattern now means the logic won't need changing later.

**Manager overrides** follow the same free-driver rule as auto-assign: Jamal can assign or reassign to a driver who is not out on a delivery and has fewer than 3 orders. He can't move an order that is already out for delivery.

## 1. Database

The schema lives in `backend/migrations/0001_init.sql`, which is applied locally with `sqlite3` and on Cloudflare with `wrangler d1 migrations apply`.

**Column types that work on both SQLite and D1:**
- `INTEGER PRIMARY KEY` ids
- `TEXT` for timestamps, stored as ISO-8601 UTC strings
- `INTEGER` 0/1 for true/false values
- `CHECK` constraints that limit the allowed status values

| Table | Columns |
|---|---|
| `managers` | id, name, **email (unique)**, phone, password_hash (local login only) |
| `drivers` | id, name, **email (unique)**, phone, vehicle, license_plate, max_orders (=3), password_hash (local login only) |
| `orders` | id, tracking_number, customer_name, customer_phone, address, city, package_description, weight_kg, status, created_at, updated_at |
| `assigned_orders` | id, order_id → orders, driver_id → drivers, assigned_at, assigned_by (`auto` / `manager`), is_active |
| `deliveries` | id, assigned_order_id → assigned_orders, order_id, driver_id, started_at, finished_at, outcome (`success` / `failed` / null), failure_reason |

- `orders.status` holds the current state of the order.
- `assigned_orders` is the assignment history: a reassignment ends the old row (`is_active = 0`) and adds a new one.
- `deliveries` gets one row per delivery attempt, so an order that failed and was retried has two rows.

**Seed data:**
- Jamal (manager), plus 4 drivers with fake names, vehicles and plates.
- Each person gets an email such as `jamal@demo.test` or `driver1@demo.test`. On Cloudflare, these become the real email addresses of the people you invite.
- 20 orders with fake customers and addresses, generated with Faker using a fixed random seed so the data is the same on every reset.
- Auto-assign runs once on the seeded orders, which gives 12 assigned and 8 pending.
- Demo login details are in `README.md`.

## 2. Manager dashboard (`/manager`)

- **Summary bar:** order count per status, and each driver's state: *free (n/3)*, *full*, or *out on delivery*.
- **Pending (unassigned)** table:
  - per-row "Assign to…" dropdown to assign by hand
  - "Auto-assign now" button
- **Under review** table, which starts empty:
  - shows the driver, attempt time and failure reason
  - a "Return to pending" button on each row
- **Assigned** table, so Jamal can override: move an order to another driver, or unassign it.
- **Out for delivery** table (read-only), so Jamal can watch what's on the road.

## 3. Driver view (`/driver`)

A logged-in driver only ever sees their own data.

- **Assigned (n/3)** list, with a **Start delivery** button that moves all of these orders to out-for-delivery.
- **Out for delivery** list, with **Delivered** and **Failed** buttons on each order. Failed asks for an optional reason.
- **Recent deliveries:** the last 10 reported, with a Delivered / Not delivered tag.

## 4. Order input: fake store website (`storefront/`)

A separate site that plays the part of an online shop. It has **one page** and calls **one endpoint**.

- **Form fields:** every field the `orders` table needs from a customer, all required unless noted:

  | Field | Check |
  |---|---|
  | customer_name | 2–100 characters |
  | customer_phone | digits, spaces, `+ - ( )`; 7–20 characters |
  | address | 5–200 characters |
  | city | 2–100 characters |
  | package_description | 2–200 characters |
  | weight_kg | number, more than 0 and up to 100 |

- **Filled in by the server, not the form:** id, tracking_number (e.g. `TRK-7F3K2Q`), status (`pending`), created_at, updated_at.
- **Submit:** posts to `POST /api/intake/orders`. The backend checks the same rules again, saves the order as **pending**, and immediately runs auto-assign.
- **After a successful submit:** the page shows the tracking number and clears the form.
- **If something is wrong:** the backend's error messages are shown next to the matching fields.
- **"Fill with sample data" button:** fills the form with random fake values so you can test quickly. It still sends a single normal order, so the endpoint stays the same.

**Resetting the demo data** is no longer a button anywhere. It's a terminal command: `uv run python -m app.seed --reset`.

## API

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST | `/api/auth/login` | anyone | **local only:** log in; sets the cookie |
| POST | `/api/auth/logout` | logged in | **local only:** log out |
| GET | `/api/auth/me` | logged in | current user and role (both modes) |
| POST | `/api/intake/orders` | **storefront (no login)** | the **only** way to create an order; then auto-assign runs. Returns the new order's id and tracking number. |
| GET | `/api/orders?status=` | manager | list orders |
| POST | `/api/orders/auto-assign` | manager | run auto-assign now |
| POST | `/api/orders/{id}/assign` | manager | assign or reassign to `{driver_id}` |
| POST | `/api/orders/{id}/unassign` | manager | assigned → pending |
| POST | `/api/orders/{id}/requeue` | manager | under-review → pending |
| GET | `/api/drivers` | manager | drivers with their current load and state |
| GET | `/api/me/orders` | driver | the driver's own assigned and out-for-delivery orders, plus history |
| POST | `/api/me/start-delivery` | driver | all assigned → out-for-delivery |
| POST | `/api/deliveries/{id}/result` | driver (owner only) | `{success, reason?}` → completed or under-review |

**About the intake endpoint:**
- It's public, because a real store would call it from outside our app.
- For the MVP, the protection is strict input checks.
- If that's not enough later, the store can send a shared key in an `X-Intake-Key` header (set with `INTAKE_API_KEY`; off by default). On Cloudflare, rate limiting can be added too.

## Project layout

```
cs-399-delivery-system/
├── .gitignore
├── backend/
│   ├── pyproject.toml       # uv project + dependencies
│   ├── uv.lock
│   ├── .python-version      # 3.13
│   ├── .env.example
│   ├── migrations/
│   │   └── 0001_init.sql    # plain SQL schema; also used by `wrangler d1 migrations apply`
│   ├── app/
│   │   ├── main.py          # FastAPI app (API only)
│   │   ├── config.py        # settings from env vars / .env (AUTH_MODE, DB path, secrets)
│   │   ├── db.py            # the ONLY database adapter: run a query, run a batch (sqlite3 now, D1 later)
│   │   ├── repo.py          # every SQL query as a named function; goes through db.py only
│   │   ├── schemas.py       # Pydantic request/response models
│   │   ├── auth/
│   │   │   ├── __init__.py  # current_user(): returns the logged-in user, using whichever mode is set
│   │   │   ├── local.py     # email + password → signed cookie
│   │   │   └── cf_access.py # stub for later: check the Cloudflare Access token, look up by email
│   │   ├── services.py      # status transitions + auto-assign rules (read → decide → batch write)
│   │   ├── seed.py          # fake data
│   │   └── routers/         # auth, intake, orders, drivers, deliveries
│   └── tests/               # pytest: transitions, auto-assign, permissions, races
├── frontend/                # Vite React app
│   ├── package.json
│   ├── vite.config.js       # dev proxy: /api → localhost:8000
│   └── src/
│       ├── api.js           # fetch wrapper; base URL = VITE_API_BASE_URL or '' (same domain)
│       ├── App.jsx          # routes + login guard (uses /api/auth/me)
│       └── pages/           # Login, Manager, Driver
├── storefront/              # fake store website (Vite React, one page)
│   ├── package.json
│   ├── vite.config.js       # dev server on :5174; proxy /api → localhost:8000
│   └── src/
│       └── App.jsx          # order form → POST /api/intake/orders (base URL = VITE_API_BASE_URL or '')
├── README.md                # how to run + demo logins
└── PLAN.md
```

**Local development** uses three terminals. Both Vite apps forward `/api` to the backend, so neither needs cross-site (CORS) setup locally.

Terminal 3, the fake store on :5174:

```bash
cd storefront && npm run dev
```

Terminal 1, the API on :8000:

```bash
cd backend && uv run uvicorn app.main:app --reload
```

Terminal 2, the app on :5173:

```bash
cd frontend && npm run dev
```

Tests:

```bash
cd backend && uv run pytest
```

## Build order

0. **Repo setup:**
   - create the Vite React apps in `frontend/` and `storefront/`
   - add the backend dependencies with `uv add` (fastapi, uvicorn, pydantic-settings, pyjwt, bcrypt, faker; pytest and httpx for tests only)
   - add the root `.gitignore` and remove the placeholder `backend/main.py`
   - make the first commit
1. **Backend foundation:**
   - `migrations/0001_init.sql`
   - `db.py` adapter, `repo.py` queries, `seed.py`, config
2. **Business logic:** status transitions and auto-assign, with pytest tests for:
   - every allowed and refused move
   - the refill rule
   - two clicks at once on the same order
3. **Auth:** the `current_user()` switch with the local mode, plus tests that a driver can't reach another driver's orders or manager endpoints.
4. **API routes** from the table above, including the intake endpoint and its tests: valid order, each field rejected, and auto-assign after intake.
5. **Frontend:** login page, Manager dashboard, Driver view.
6. **Storefront:** the order form, the confirmation with the tracking number, field errors, and "Fill with sample data".
7. **Docs:** `.env.example`, README with run steps and demo logins.
8. **End-to-end run-through in the browser:**
   - log in as Jamal and check 8 pending / 12 assigned
   - log in as a driver, start the delivery, mark 2 delivered and 1 failed
   - check that the driver gets refilled, Jamal sees 1 under review, and requeueing it works
   - submit an order on the storefront and watch it appear on Jamal's dashboard or a driver's list

## Future: Cloudflare deployment

> **Not part of the MVP build.** This section records where the app is going, so the choices above line up with it.

### Where each piece would run

| Piece | Cloudflare service | Notes |
|---|---|---|
| Frontend | **Cloudflare Pages** | `npm run build` output (`frontend/dist`) is deployed as a static site. Set `VITE_API_BASE_URL` only if the API is on a different domain. |
| Storefront | **Cloudflare Pages** (its own project) | Deployed on its own domain, e.g. `store.example.com`, with `VITE_API_BASE_URL` pointing at the API. Because it's on a different domain, the API must allow requests from the store's domain for `/api/intake/*` only (`INTAKE_ALLOWED_ORIGINS`). |
| Backend API | **Cloudflare Workers (Python)** | FastAPI runs on Python Workers via their ASGI support. **Check the current status first:** Python Workers have been in beta, and only some packages are supported. If they're too limiting, port the API to a TypeScript Worker (e.g. Hono). The plain SQL in `repo.py` and the read → decide → write pattern carry over directly. |
| Database | **Cloudflare D1** | SQLite-compatible. Create it with `wrangler d1 create`, then apply `backend/migrations/` with `wrangler d1 migrations apply`. `db.py` switches from `sqlite3` to the D1 connection the Worker provides (`env.DB`): one query becomes `prepare().bind().all()`, and one batch becomes `env.DB.batch([...])`. |
| Login | **Cloudflare Access** (Zero Trust) | Access protects the site and the API; users sign in with a one-time email code or Google. Every request then includes a `Cf-Access-Jwt-Assertion` token. `auth/cf_access.py` checks that token against the team's public keys, reads the email, and looks up the manager or driver with that email. **Roles stay in our database**: Access proves *who* someone is, and the app decides *what they can do*. The intake path `/api/intake/*` needs a **Bypass** policy, because the store has no login. Alternatively, give the store an Access service token. |
| Same domain | Workers route | Serve the frontend at `app.example.com/*` and the API at `app.example.com/api/*` so cookies and the Access token work without CORS. |

### What the local build already does to make this easy

- **One database adapter (`db.py`):** only this file talks to SQLite, so moving to D1 changes one file.
- **Plain `.sql` migrations:** D1 can apply them directly; there's no ORM schema to translate.
- **Batch writes with conditional updates:** these match how D1 handles transactions.
- **SQLite-compatible types only:** timestamps and true/false values are stored in forms D1 also uses.
- **Users identified by email:** this is exactly what Cloudflare Access provides.
- **Login behind one `current_user()` function:** setting `AUTH_MODE=cloudflare_access` replaces password login with Access. The routes and the frontend's `/api/auth/me` call don't change.
- **Frontend and backend separate**, with a configurable API base URL: this matches Pages plus a Worker.
- **A small set of pure-Python dependencies**, which fits Python Workers. Once Access handles login, password login and bcrypt aren't needed in production.

### Migration checklist (for later)

1. Create the D1 database and apply the migrations; seed it with the real emails of the demo users.
2. Write the D1 version of `db.py` and the Worker entry point (`wrangler.toml` with the `DB` connection).
3. Fill in `auth/cf_access.py` and set `AUTH_MODE=cloudflare_access`, along with the Access team domain and app id.
4. Deploy `frontend/dist` to Pages and set up the `/api/*` route to the Worker.
5. Deploy `storefront/dist` to its own Pages project. Set `VITE_API_BASE_URL` for it, and add its domain to `INTAKE_ALLOWED_ORIGINS`.
6. Create an Access application and add a policy that allows the invited emails, plus a Bypass policy (or a service token) for `/api/intake/*`.
7. Repeat the end-to-end run-through on the live URLs.

## Feature plans

One file per feature in `docs/plans/`. A feature plan links back here for shared context instead of copying it. When a feature ships, move its summary into the sections above and keep the plan file as the record.

| Feature | Status | Plan |
|---|---|---|
| Voice message for failed deliveries | Draft, not built | [docs/plans/voice-message.md](docs/plans/voice-message.md) |

## Still open

1. **Audience size:** this matters once the app is deployed. With 4 drivers, several guests would share each driver login. The number of drivers can be changed in the seed data whenever we need.
2. **Passwords (local only):** planned as one shared demo password for every account, unless you want a different password per user. On Cloudflare this goes away, because Access handles sign-in.
