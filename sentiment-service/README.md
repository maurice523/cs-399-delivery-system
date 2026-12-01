# Routewise sentiment service

A small HTTP service that scores **how negative** a driver note or customer-service ticket sounds. The Routewise backend uses that score for up to 10 points each (driver message, customer service) in an exception's 100-point priority score. The design is in the exception-management plan; the model choice is made in [bakeoff/](bakeoff/).

It runs a small open-source Hugging Face model (8-bit ONNX, run with ONNX Runtime, no PyTorch), not a frontier LLM. The [bake-off](bakeoff/bakeoff.ipynb) compared three models and chose **`cardiff`**, the only one the service ships. It's deployed on Google Cloud Run because Cloudflare's Python Workers can't run ONNX models.

| Model | Source | Labels | Negativity = |
|---|---|---|---|
| `cardiff` (**shipped**) | `cardiffnlp/twitter-roberta-base-sentiment-latest` | negative, neutral, positive | P(negative) |
| `emotion` (bake-off only) | `j-hartmann/emotion-english-distilroberta-base` | anger, disgust, fear, joy, neutral, sadness, surprise | P(anger) + P(disgust) + P(fear) + P(sadness), max 1 |
| `sst2` (bake-off baseline only) | `distilbert/distilbert-base-uncased-finetuned-sst-2-english` | NEGATIVE, POSITIVE | P(NEGATIVE) |

The exact Hugging Face repository, revision, file sizes and checksums are pinned in [models.json](models.json).

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and internet access once, to download the model (about 130 MB, or 280 MB with all three bake-off models).

```bash
cd sentiment-service
uv sync
uv run python scripts/fetch_models.py          # cardiff; add --all for every bake-off model
SERVICE_KEY=dev-key uv run uvicorn sentiment_service.app:app --port 8001
```

Try it:

```bash
curl -s localhost:8001/analyze -H 'X-Service-Key: dev-key' -H 'Content-Type: application/json' \
  -d '{"text": "Third time asking, where is my order?? This is unacceptable."}'
```

```json
{"model": "cardiff", "negativity": 0.92, "label": "negative",
 "scores": {"negative": 0.92, "neutral": 0.07, "positive": 0.01}}
```

(Real output, rounded here.)

## API

| Call | What it does |
|---|---|
| `POST /analyze` | Body `{"text": "...", "model": "cardiff"}` (`model` is optional; it defaults to `DEFAULT_MODEL`). Needs the header `X-Service-Key`. Returns `model`, `negativity` (0–1), `label` (the top label) and `scores` (every label). Text can be 1–2000 characters; anything past the models' 512-token limit is cut off. |
| `GET /health` | Returns `"ok"` |

Errors: `401` for a missing or wrong key, `422` for empty or overlong text or a model that isn't loaded.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `SERVICE_KEY` | none, **required** | The shared secret. The backend sends it as `X-Service-Key`. |
| `MODELS` | `cardiff` | The models to load. For the other bake-off models, run `fetch_models.py` for them first. |
| `DEFAULT_MODEL` | first in `MODELS` | Used when a request names no model |
| `MODELS_DIR` | `./models` | Where `fetch_models.py` put the files |
| `ORT_THREADS` | `1` | ONNX Runtime threads per request |

## Tests

```bash
uv run pytest
```

The tests that run the real models are skipped if the models haven't been downloaded.

## Deploy to Cloud Run

The Google Cloud project is `routewise-sentiment-9d82`, in region `us-east1`. The Docker build downloads the pinned models itself, so only the source is uploaded.

```bash
cd sentiment-service
gcloud run deploy routewise-sentiment --source . \
  --region us-east1 --allow-unauthenticated \
  --cpu 1 --memory 1Gi --concurrency 8 --min-instances 0 --max-instances 2 \
  --set-env-vars MODELS=cardiff,SERVICE_KEY=<the shared secret>
```

- **Billing:** keep Cloud Run's default *request-based* billing (no `--no-cpu-throttling`), because the free allowance covers only that.
- **Access:** "allow unauthenticated" means Cloud Run lets requests through, and the service itself still rejects anything without the key.
- **Shutting down:** when the project ends, delete the whole Google Cloud project with `gcloud projects delete routewise-sentiment-9d82`.
