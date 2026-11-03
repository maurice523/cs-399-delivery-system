import pytest

from app import repo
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
def fleet_db(empty_db) -> Database:
    """Jamal and four free drivers, no orders yet."""
    stmts = [repo.insert_manager("Jamal", "jamal@demo.test", "+1 555-0000", None)]
    for n in range(1, 5):
        stmts.append(repo.insert_driver(f"Driver {n}", f"driver{n}@demo.test", "+1 555-0000", "Van", f"PLATE{n}", 3, None))
    empty_db.batch(stmts)
    return empty_db


@pytest.fixture
def db(empty_db) -> Database:
    seed(empty_db, TEST_PASSWORD)
    return empty_db
