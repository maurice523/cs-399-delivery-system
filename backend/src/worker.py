"""Cloudflare Worker entry point: runs the FastAPI app (see wrangler.jsonc)."""

from workers import asgi

from app.main import app

Default = asgi.entrypoint(app)
