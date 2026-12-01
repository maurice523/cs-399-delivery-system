# Routewise sentiment service, for Google Cloud Run.
# The build downloads the pinned models itself (checked against models.json),
# so `gcloud run deploy --source .` only uploads the small source tree.

FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Packages first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Only the shipped model (cardiff, the bake-off winner); the other bake-off models stay out.
COPY models.json ./
COPY scripts/fetch_models.py scripts/
RUN python scripts/fetch_models.py

COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

ENV PATH="/app/.venv/bin:$PATH" MODELS_DIR=/app/models PYTHONUNBUFFERED=1
RUN useradd --system --no-create-home app
USER app

# Cloud Run sets PORT (8080 by default).
CMD ["sh", "-c", "exec uvicorn sentiment_service.app:app --host 0.0.0.0 --port ${PORT:-8080} --no-access-log"]
