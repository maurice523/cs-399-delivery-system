import pytest

from app.auth import local
from app.db import Database
from app.seed import seed

TEST_PASSWORD = "test-password"


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch):
    monkeypatch.setattr(local, "BCRYPT_ROUNDS", 4)


@pytest.fixture
def empty_db(tmp_path) -> Database:
    db = Database(tmp_path / "test.db")
    db.migrate()
    return db


@pytest.fixture
def db(empty_db) -> Database:
    seed(empty_db, TEST_PASSWORD)
    return empty_db
