# Dispatch: package tracking MVP

Orders arrive from a store website, get assigned to a free driver automatically, and move through
`pending → assigned → out-for-delivery → completed` (or `under-review` when a delivery fails).
Jamal, the manager, can step in at any point. The full design and the reasons behind it are in [PLAN.md](PLAN.md).

| Part | Folder | Local address |
|---|---|---|
| API (FastAPI + SQLite) | `backend/` | http://localhost:8000 |
| Manager and driver app (React) | `frontend/` | http://localhost:5173 |
| Fake store website (React) | `storefront/` | http://localhost:5174 |

## Run it

You need [uv](https://docs.astral.sh/uv/) (Python 3.13) and Node.js. Use three terminals.

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

```bash
cd storefront && npm install && npm run dev
```

The first start of the API creates `backend/delivery.db` and fills it with Jamal, 4 drivers and 20 orders
(12 assigned, 8 pending). Both web apps forward `/api` to the API, so no extra setup is needed.

## Demo logins

Open http://localhost:5173. The login page has one-tap buttons for these accounts, all with the password `demo1234`.

| Who | Email |
|---|---|
| Jamal (manager) | `jamal@demo.test` |
| Drivers 1 to 4 | `driver1@demo.test` … `driver4@demo.test` |

## Try it

1. Sign in as Jamal. Pending shows 8 orders, because every driver already holds 3.
2. In a private window (a browser keeps one login per address, so a normal window would sign Jamal out), sign in as a driver and press **Start delivery**, then mark each order **Delivered** or **Not delivered**.
3. When the driver reports the last order of the run, they are topped up with pending orders automatically.
4. A not-delivered order appears in Jamal's **Under review** list. **Return to pending** puts it back in the queue.
5. Open http://localhost:5174, press **Fill with sample data**, then **Place order**. The order shows up in the manager's view within a few seconds.

Screens refresh every 3 seconds, so changes made in one window appear in the others.

## Rules in one place

- A driver is **free** when they are not out on a delivery and hold fewer than 3 orders. Free drivers get the oldest pending order, fewest-orders-first.
- **Start delivery** takes all of a driver's assigned orders out at once.
- The manager can reassign or unassign orders that are not yet out for delivery. Unassigning holds an order as pending until it is assigned or **Auto-assign now** is pressed.

## Tests

```bash
cd backend && uv run pytest
```

## Reset the demo data

```bash
cd backend && uv run python -m app.seed --reset
```

## Settings

Backend settings live in `backend/.env` (see `backend/.env.example`). Set your own `SECRET_KEY` before putting
this anywhere other than your laptop. The two web apps have optional `.env.local` files too
(`frontend/.env.example`, `storefront/.env.example`).

## Deploying later

The plan to move to Cloudflare (Pages, D1 and Access) is in [PLAN.md](PLAN.md#future-cloudflare-deployment).
The code is already arranged for it: all database access goes through `backend/app/db.py`, the schema is plain SQL in
`backend/migrations/`, and login is behind one switch in `backend/app/auth/`.
