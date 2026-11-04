import pytest

from tests.sync import repo, sync_db
from app.auth import local
from app.db import Database
from tests.sync import seed_module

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
def fleet_db(empty_db) -> Database:
    """Jamal and four free drivers, no orders yet."""
    password_hash = local.hash_password(TEST_PASSWORD)
    stmts = [repo.insert_manager("Jamal", "jamal@demo.test", "+1 555-0000", password_hash)]
    for n in range(1, 5):
        stmts.append(
            repo.insert_driver(f"Driver {n}", f"driver{n}@demo.test", "+1 555-0000", "Van", f"PLATE{n}", 3, password_hash)
        )
    sync_db(empty_db).batch(stmts)
    return empty_db


@pytest.fixture
def db(empty_db) -> Database:
    seed_module.seed(empty_db, TEST_PASSWORD)
    return empty_db


@pytest.fixture
def make_client(monkeypatch):
    """Build an API client on a given database; logs in with log_in(client, email)."""
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app

    clients = []

    def build(database):
        app.dependency_overrides[get_db] = lambda: database
        client = TestClient(app)
        clients.append(client)
        return client

    yield build
    app.dependency_overrides.clear()
