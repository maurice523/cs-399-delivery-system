# Routewise: package tracking MVP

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
cd backend && uv sync && uv run uvicorn app.main:app --reload --app-dir src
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

## Voice input

On the **Not delivered** form, a driver can press **Record message** and speak the reason. The app turns it into text on their own device (nothing is uploaded) and puts it in the reason box to check and edit before confirming. The design, the model comparison and the test results are in [docs/plans/voice-message.md](docs/plans/voice-message.md).

**One-time setup** on every machine (needs internet, about 78 MB, safe to run again):

```bash
cd frontend && npm install && npm run fetch-model
```

The model and the runtime files go into `frontend/public/models/` and `frontend/public/ort/`, which git ignores. If `huggingface.co` is blocked on your network, copy `frontend/public/models/` from a teammate who has already run it.

**Using it:** sign in as a driver, press **Start delivery**, then **Not delivered**, then **Record message**. The browser asks for the microphone the first time. Speak for up to 30 seconds and press **Stop recording**; after a couple of seconds the text appears in the box.

**Good to know**
- Chrome is the target browser. The microphone only works on `localhost` or an `https` address.
- If the model hasn't been downloaded, or the browser can't record, the Record button simply doesn't appear and typing works as before.
- The model is set in `frontend/voice-model.json` (currently Moonshine tiny, the largest model that fits Cloudflare Pages' 25 MiB per-file limit). To switch, change `modelId` there and run `npm run fetch-model`.
- To compare models with your own voice, run `npm run dev` and open http://localhost:5173/voice-lab (development only). Add audio files, or record clips, type what was said, and run. Fetch the other candidates first with `npm run fetch-model -- --model onnx-community/moonshine-base-ONNX` (also `onnx-community/whisper-tiny.en` and `onnx-community/moonshine-tiny-ONNX`).
- `npm run build` copies everything in `frontend/public/` into `frontend/dist/`, so before building for a release keep only the model you use in `frontend/public/models/`.

## Rules in one place

- A driver is **free** when they are not out on a delivery and hold fewer than 3 orders. Free drivers get the oldest pending order, fewest-orders-first.
- **Start delivery** takes all of a driver's assigned orders out at once.
- The manager can reassign or unassign orders that are not yet out for delivery. Unassigning holds an order as pending until it is assigned or **Auto-assign now** is pressed.

## Tests

```bash
cd backend && uv run pytest
```

```bash
cd frontend && npm test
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

Deploying to Cloudflare (Pages, a Python Worker, D1 and Access) at routewise.mauriceneme.com: see [docs/cloudflare-setup.md](docs/cloudflare-setup.md) and [PLAN.md](PLAN.md#cloudflare-deployment).
The code is already arranged for it: all database access goes through `backend/src/app/db.py`, the schema is plain SQL in
`backend/migrations/`, and login is behind one switch in `backend/src/app/auth/`.
