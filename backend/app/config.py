from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Read from environment variables or backend/.env (see .env.example)."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_path: Path = BACKEND_DIR / "delivery.db"
    auth_mode: Literal["local", "cloudflare_access"] = "local"
    secret_key: str = "dev-only-change-me"
    demo_password: str = "demo1234"
    seed_on_empty: bool = True
    intake_api_key: str | None = None
    intake_allowed_origins: list[str] = []


settings = Settings()
