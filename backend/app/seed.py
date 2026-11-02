"""Demo data: manager Jamal, 4 drivers and 20 orders.

Auto-assign runs once at the end, which leaves 12 orders assigned (3 per
driver) and 8 pending. A fixed random seed gives the same data every time.

    uv run python -m app.seed           # seed only if the database is empty
    uv run python -m app.seed --reset   # wipe everything and seed again
"""

import argparse
import random
from datetime import datetime, timedelta, timezone

from faker import Faker

from app import repo, services
from app.auth.local import hash_password
from app.config import settings
from app.db import Database, get_db, to_iso

RANDOM_SEED = 399
DRIVER_COUNT = 4
ORDER_COUNT = 20
MAX_ORDERS_PER_DRIVER = 3

VEHICLES = ["Ford Transit", "Mercedes Sprinter", "Ram ProMaster", "Nissan NV200", "Chevy Express"]
PACKAGES = [
    "Books",
    "Laptop",
    "Kitchen blender",
    "Running shoes",
    "Phone case and charger",
    "Board game",
    "Winter jacket",
    "Coffee beans (2 bags)",
    "Desk lamp",
    "Vitamins",
    "Bluetooth speaker",
    "Yoga mat",
    "Printer ink",
    "Toy building set",
    "Houseplant",
]


def fake_phone(rng: random.Random) -> str:
    return f"+1 {rng.randint(200, 989)}-555-{rng.randint(0, 9999):04d}"


def seed(db: Database, password: str) -> None:
    fake = Faker("en_US")
    fake.seed_instance(RANDOM_SEED)
    rng = random.Random(RANDOM_SEED)

    stmts = [repo.insert_manager("Jamal", "jamal@demo.test", fake_phone(rng), hash_password(password))]
    for n in range(1, DRIVER_COUNT + 1):
        stmts.append(
            repo.insert_driver(
                name=fake.name(),
                email=f"driver{n}@demo.test",
                phone=fake_phone(rng),
                vehicle=rng.choice(VEHICLES),
                license_plate=fake.license_plate(),
                max_orders=MAX_ORDERS_PER_DRIVER,
                password_hash=hash_password(password),
            )
        )

    # Orders arrived over the last few hours, oldest first.
    first_arrival = datetime.now(timezone.utc) - timedelta(hours=3)
    for n in range(ORDER_COUNT):
        order = {
            "tracking_number": services.new_tracking_number(rng),
            "customer_name": fake.name(),
            "customer_phone": fake_phone(rng),
            "address": fake.street_address(),
            "city": fake.city(),
            "package_description": rng.choice(PACKAGES),
            "weight_kg": round(rng.uniform(0.3, 25), 1),
            "created_at": to_iso(first_arrival + timedelta(minutes=9 * n)),
        }
        stmts.append(repo.insert_order(order, order["created_at"]))

    db.batch(stmts)
    services.auto_assign(db)


def seed_if_empty(db: Database, password: str) -> bool:
    if repo.manager_count(db) > 0:
        return False
    seed(db, password)
    return True


def reset(db: Database, password: str) -> None:
    db.batch(repo.delete_everything())
    seed(db, password)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete all data and seed again")
    args = parser.parse_args()

    db = get_db()
    db.migrate()
    if args.reset:
        reset(db, settings.demo_password)
        print("Database reset and seeded.")
    elif seed_if_empty(db, settings.demo_password):
        print("Database seeded.")
    else:
        print("Database already has data; use --reset to start over.")
    print(f"Orders by status: {repo.count_orders_by_status(db)}")
    print(f"Database file: {db.path}")


if __name__ == "__main__":
    main()
