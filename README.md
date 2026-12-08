# Routewise: delivery exception management

Routewise helps a regional delivery company find, rank and resolve disrupted deliveries without replacing its transportation system. The brief it answers is [docs/problem_statement.md](docs/problem_statement.md).

- **Detection.** Events from drivers, carriers, customer service and the store are gathered per order. Rules turn the problems into **cases**: delays, failed attempts, wrong addresses, damage, refusals and missed pickups.
- **Queue.** Each case gets a **priority score out of 100**, and the queue is sorted by it. 80 points come from rules (deadline, delay, customer segment, severity). 20 come from the tone of the driver's message and the customer's ticket, scored by a small open-source sentiment model. Every case shows how its score adds up.
- **Case workspace.** Dispatchers work a case through to an outcome: an owner, a status, actions, a timeline and a recommended next step. If two people edit the same case at once, the second is warned and nothing is lost.
- **Customer service.** Staff log tickets and draft customer updates from templates.
- **Manager tools.** The manager imports carrier and ticket CSV files and has a dashboard of recurring causes.

**Current development:** the build plan, the decisions behind it and the build status are in [docs/plans/exception-management.md](docs/plans/exception-management.md). Start with its "Where things stand" section. `docs/` is git-ignored, so the plan exists only on the development machine. The architecture and commands for working on the code are in [CLAUDE.md](CLAUDE.md).

## The parts

| Part | Folder | Local address |
|---|---|---|
| API (FastAPI; SQLite locally, Cloudflare D1 when deployed) | `backend/` | http://localhost:8000 |
| Staff and driver app (React + Vite) | `frontend/` | http://localhost:5173 |
| Fake store website that sends orders (React + Vite) | `storefront/` | http://localhost:5174 |
| Sentiment service (open-source `cardiff` model, Google Cloud Run) | `sentiment-service/` | http://localhost:8001 |

## Run it

You need [uv](https://docs.astral.sh/uv/) (Python 3.13) and Node.js. Use one terminal per part.

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload --app-dir src
```

```bash
cd frontend && npm install && npm run dev
```

```bash
cd storefront && npm install && npm run dev
```

The first start of the API creates `backend/delivery.db`. It fills the database with the staff accounts, 4 drivers, 30 days of delivery history with resolved cases, about 10 cases open right now, and 20 live orders. Both web apps forward `/api` to the API.

**Sentiment is optional.** Without `SENTIMENT_URL`, everything works and messages show as "not analyzed". To score messages, run the service locally or point the backend at the deployed one (see [Settings](#settings)). The service, the model choice and its bake-off notebook are described in [sentiment-service/README.md](sentiment-service/README.md).

## Demo logins

Open http://localhost:5173. The login page has one-tap buttons for every account. The password is `demo1234`.

| Role | Accounts | What they do |
|---|---|---|
| Manager | `jamal@demo.test` | Everything, plus the dashboard, CSV import and the order board |
| Dispatcher | `dana@`, `marcus@`, `priya@demo.test` | Work the queue, own cases, change status and type, send customer updates |
| Customer service | `lena@`, `omar@demo.test` | Log tickets, add notes, send customer updates |
| Driver | `driver1@` … `driver4@demo.test` | Deliver orders; report "Not delivered" with a reason and an optional typed or spoken message |

## Try it

With the seed data:

1. Sign in as Dana. The queue lists open cases by score, and each row shows the parts of its score.
2. In a private window, sign in as Driver 1. Press **Start delivery**, then **Not delivered**, pick **Damaged**, and add a message.
   - Within a few seconds, the case appears in Dana's queue. Screens refresh every 3 seconds.

From an empty start, one order through the whole platform:

1. Sign in as Jamal, open **Orders** and press **Reset No Data**. Every order and case is deleted; staff, drivers and customers stay.
2. Open the store at http://localhost:5174. Pick a customer (for example Lehigh Valley Medical Supply, a key account) or enter a new one, pick a city from the list (for example Newark), choose a delivery deadline such as **In 2 hours**, and place the order. Note the tracking number. The order goes to a free driver (see Jamal's **Orders** board and "How orders reach drivers" below).
3. Sign in as that driver: **Start delivery**, then **Not delivered**, **Damaged**, with a message. A case opens in the queue, scored on the deadline, the key account and the damage.
4. Sign in as Lena: **New ticket** with the tracking number and the customer's words. The ticket joins the case.
5. Sign in as Dana and open the case: follow the recommended next step (request a reship; she becomes the owner), draft a customer update, edit it and mark it as sent, then resolve the case as reshipped. The order is completed, the case is under **Resolved today**, its timeline tells the whole story, and Jamal's dashboard counts it.

### What the store may send

The store's intake (`POST /api/intake/orders`) checks everything that drives the queue and dispatch:

- **City.** Only the cities Routewise serves: 23 cities on 8 routes, listed by `GET /api/intake/cities` (the store's city picker) and kept in the `route_cities` table. The match ignores case and extra spaces, and the order keeps the canonical spelling. Any other city is turned down with a 422 ("We don't deliver to Springfield yet"). The city gives the order its **route**, and the route its **state** and **carrier**. An order in a contract carrier's city (for example Allentown, Keystone Freight) never goes to the fleet: it stays pending until the carrier's CSV reports it delivered.
- **Deadline.** In the future and at most **30 days** ahead. Without one, it is 5 PM Eastern on the next business day. Nothing moves a deadline afterwards: a carrier's delay report shows in the case's score instead.
- **Customer.** A picked customer works as before. Otherwise the order joins the customer with the same phone number (digits only, with or without the leading 1), or a new **occasional** customer is made, so every order has a segment.

### How orders reach drivers

A driver holds at most 3 orders and takes new ones only when not on a run (from **Start delivery** until **Finish delivery**). Orders no driver can take wait as pending, in this order: **redeliveries** first (orders with a failed delivery attempt), then the **earliest deadline**, then the oldest. Contract-carrier orders never go to the fleet.

Auto-assign keeps each driver's run on **one route** where it can:

1. The first order in line picks the driver: a free driver who already holds orders on its route, else the free driver with the fewest orders.
2. That driver's free slots fill with the same route's next orders, in line.
3. When the route has nothing left, the next order in line picks a driver the same way. So a driver takes another route's orders only when nobody holds that route and they have the fewest orders, and nobody sits half-empty while orders wait.

Redeliveries are all placed before any other order, so grouping never puts an ordinary order ahead of a redelivery. So six store orders, three around Newark and three around Philadelphia, make two runs of three.

When a case schedules a redelivery (or Jamal presses **Return to pending**) and no driver is free, the redelivery takes the slot of the least urgent order held by a driver who hasn't started their run, preferring a driver already on the redelivery's route. That order goes back to pending, and both orders' histories say why.

On a wrong address, a dispatcher logs **Confirmed the address** on the case and ticks **Correct the address**: a new street and a city from the served list. This works while the order is pending or held under review. The order's address, city, route and state change in the same write, and the case history shows old → new and the new route ("now on NJ-3"). Scheduling the redelivery then sends it to the right route. If every driver is on a run, the redelivery waits at the front of the line. The case page always says where its order stands in dispatch, for example "Waiting for a free driver: all 4 drivers are out on a run" or "Assigned to Driver 2; not out yet. TRK-ABC123 went back to pending to make room for this redelivery."

## Seed data

The seed is fixed, so the same day always gives the same data, and its times are relative to now, so it always looks current. It contains three patterns for the dashboard to reveal:

- Keystone Freight damages packages on route PA-3 about three times as often as anyone else.
- Wrong addresses cluster in Elizabeth, on route NJ-7.
- Tri-State Couriers' missed pickups bunch up on Friday afternoons.

To wipe the data and seed it again:

```bash
cd backend/src && uv run python -m app.seed --reset
```

## Tests

```bash
cd backend && uv run pytest
cd frontend && npm test
cd storefront && npm test
cd sentiment-service && uv run pytest
```

## Voice input

On the **Not delivered** form, a driver can press **Record message** and speak. The speech becomes text on their own device; nothing is uploaded.

The model is Moonshine tiny, set in `frontend/voice-model.json`. Download it once per machine (about 78 MB):

```bash
cd frontend && npm run fetch-model
```

If the model hasn't been downloaded, or the browser can't record, the button doesn't appear and typing still works. The design and the model comparison are in [docs/plans/voice-message.md](docs/plans/voice-message.md).

## Settings

Backend settings live in `backend/.env`, with a template in `backend/.env.example`. Set your own `SECRET_KEY` before running anywhere other than your laptop.

To turn sentiment on, set two things:
- `SENTIMENT_URL`: the service address
- `SENTIMENT_KEY`: the service's shared `SERVICE_KEY`

Keep the key out of git.

The two web apps have optional `.env.local` files (`frontend/.env.example`, `storefront/.env.example`).

## Deploying

Everything runs on Cloudflare at `routewise.mauriceneme.com`:
- the API as a Python Worker with D1;
- the frontend and the storefront as static-asset Workers.

The sentiment service runs on Google Cloud Run. The API Worker reaches it through two Worker secrets, `SENTIMENT_URL` and `SENTIMENT_KEY` (`npx wrangler secret put … --name routewise-api`). Database changes go out with `npx wrangler d1 migrations apply routewise --remote`, before the API that needs them. Migration `0007_route_cities.sql` brings the served cities with it and gives existing orders in those cities their route, so apply it before deploying the API that rejects other cities. The steps are in [docs/cloudflare-setup.md](docs/cloudflare-setup.md) and [sentiment-service/README.md](sentiment-service/README.md).
