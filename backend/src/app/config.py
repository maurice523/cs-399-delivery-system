import sys
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent  # the backend/ folder
# Pyodide, the Python inside a Cloudflare Worker, reports this platform.
IN_WORKER = sys.platform == "emscripten"
DEFAULT_SECRET_KEY = "dev-only-secret-change-me-before-deploying"


class Settings(BaseSettings):
    """Read from environment variables or backend/.env (see .env.example)."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_path: Path = BACKEND_DIR / "delivery.db"
    auth_mode: Literal["local", "cloudflare_access"] = "local"
    secret_key: str = DEFAULT_SECRET_KEY
    cookie_secure: bool = False  # set true when served over https
    session_hours: int = 12
    demo_password: str = "demo1234"
    seed_on_empty: bool = True
    intake_api_key: str | None = None
    intake_allowed_origins: list[str] = []
    cf_access_team_domain: str | None = None  # e.g. yourteam.cloudflareaccess.com
    cf_access_aud: str | None = None  # the Access application's AUD tag
    # The sentiment service (sentiment-service/, on Cloud Run). No URL: sentiment is off,
    # every case's sentiment stays "none" and the rest of the app works as before.
    sentiment_url: str | None = None
    sentiment_key: SecretStr | None = None  # sent as X-Service-Key; never logged or returned
    sentiment_model: str | None = None  # e.g. "cardiff"; unset: the service's default


settings = Settings()


def apply_worker_env(env) -> None:
    """Copy settings from the Worker's vars and secrets (env), which are not in os.environ."""
    for name in Settings.model_fields:
        value = getattr(env, name.upper(), None)
        if value is None:
            continue
        value = value.to_py() if hasattr(value, "to_py") else value
        if name == "intake_allowed_origins" and isinstance(value, str):
            value = [o.strip() for o in value.split(",") if o.strip()]
        elif name in ("cookie_secure", "seed_on_empty"):
            value = str(value).lower() in ("1", "true", "yes")
        elif name == "session_hours":
            value = int(value)
        elif name == "sentiment_key":
            value = SecretStr(str(value))
        setattr(settings, name, value)
