from tests.sync import repo, sync_db
from app.auth.local import verify_password
from tests.sync import seed_module
from tests.conftest import TEST_PASSWORD


def test_seed_counts(db):
    assert repo.manager_count(db) == 1
    assert len(repo.drivers_with_load(db)) == 4
    assert repo.count_orders_by_status(db) == {"assigned": 12, "pending": 8}


def test_seed_gives_each_driver_three_orders(db):
    assert [d["assigned_count"] for d in repo.drivers_with_load(db)] == [3, 3, 3, 3]


def test_oldest_orders_are_assigned_first(db):
    orders = repo.list_orders(db)
    assert all(o["status"] == "assigned" for o in orders[:12])
    assert all(o["status"] == "pending" for o in orders[12:])


def test_demo_users_can_be_found_by_email(db):
    jamal = repo.find_user_by_email(db, "JAMAL@demo.test")
    assert jamal["role"] == "manager" and jamal["name"] == "Jamal"
    assert verify_password(TEST_PASSWORD, jamal["password_hash"])
    assert repo.find_user_by_email(db, "driver4@demo.test")["role"] == "driver"
    assert repo.find_user_by_email(db, "nobody@demo.test") is None


def test_seed_if_empty_does_not_seed_twice(db):
    assert seed_module.seed_if_empty(db, TEST_PASSWORD) is False
    assert len(repo.list_orders(db)) == 20


def test_reset_gives_the_same_data(db):
    before = [(o["tracking_number"], o["customer_name"]) for o in repo.list_orders(db)]
    seed_module.reset(db, TEST_PASSWORD)
    after = [(o["tracking_number"], o["customer_name"]) for o in repo.list_orders(db)]
    assert after == before
    assert repo.count_orders_by_status(db) == {"assigned": 12, "pending": 8}


def test_migrate_is_safe_to_run_again(db):
    assert db.migrate() == []
