"""Demo data: manager Jamal, 4 drivers and 20 orders.

Auto-assign runs once at the end, which leaves 12 orders assigned (3 per
driver) and 8 pending. A fixed random seed gives the same data every time.

    uv run python -m app.seed           # seed only if the database is empty
    uv run python -m app.seed --reset   # wipe everything and seed again

    # SQL for Cloudflare D1 (add --password to give the accounts a login):
    uv run python -m app.seed --sql seed.sql --manager-email you@example.com \\
        --driver-email a@example.com --driver-email b@example.com ...
"""

import argparse
import asyncio
import random
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from app import repo, services
from app.auth import local
from app.auth.local import hash_password
from app.config import settings
from app.db import Database, local_db

RANDOM_SEED = 399
DRIVER_COUNT = 4
MAX_ORDERS_PER_DRIVER = 3

VEHICLES = ["Ford Transit", "Mercedes Sprinter", "Ram ProMaster", "Nissan NV200", "Chevy Express"]

def fake_phone(rng: random.Random) -> str:
    return f"+1 {rng.randint(200, 989)}-555-{rng.randint(0, 9999):04d}"


async def seed(
    db: Database,
    password: str | None,
    manager_email: str = "jamal@demo.test",
    driver_emails: list[str] | None = None,
) -> None:
    """Demo data. With password=None nobody gets a password (Cloudflare Access does the sign-in)."""
    driver_emails = driver_emails or [f"driver{n}@demo.test" for n in range(1, DRIVER_COUNT + 1)]
    password_hash = (lambda: hash_password(password)) if password else (lambda: None)
    from faker import Faker  # local only; not installed in the Worker

    fake = Faker("en_US")
    fake.seed_instance(RANDOM_SEED)
    rng = random.Random(RANDOM_SEED)

    stmts = [repo.insert_manager("Jamal", manager_email, fake_phone(rng), password_hash())]
    for n, driver_email in enumerate(driver_emails, start=1):
        stmts.append(
            repo.insert_driver(
                name=fake.name(),
                email=driver_email,
                phone=fake_phone(rng),
                vehicle=rng.choice(VEHICLES),
                license_plate=fake.license_plate(),
                max_orders=MAX_ORDERS_PER_DRIVER,
                password_hash=password_hash(),
            )
        )

    stmts += services.demo_order_stmts()

    await db.batch(stmts)
    await services.auto_assign(db)


async def seed_if_empty(db: Database, password: str) -> bool:
    if await repo.manager_count(db) > 0:
        return False
    await seed(db, password)
    return True


async def reset(db: Database, password: str) -> None:
    await db.batch(repo.delete_everything())
    await seed(db, password)


async def write_sql(path: str, manager_email: str, driver_emails: list[str], password: str | None) -> None:
    """Seed a throwaway SQLite file, then save its rows as INSERT statements for D1."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "seed.db")
        db.migrate()
        await seed(db, password, manager_email, driver_emails)
        with closing(sqlite3.connect(db.path)) as conn:
            lines = [line for line in conn.iterdump() if line.startswith("INSERT INTO") and "d1_migrations" not in line]
    # Parents before children, so foreign keys hold while the rows go in.
    table_order = ["managers", "drivers", "orders", "assigned_orders", "deliveries"]
    lines.sort(key=lambda line: next((i for i, t in enumerate(table_order) if line.startswith(f'INSERT INTO "{t}"')), 99))
    Path(path).write_text("\n".join(lines) + "\n")
    print(f"Wrote {len(lines)} rows to {path}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete all data and seed again")
    parser.add_argument("--sql", metavar="FILE", help="write SQL for Cloudflare D1 instead of using the local database")
    parser.add_argument("--password", help="with --sql: give every account this password (default: no passwords, for Cloudflare Access)")
    parser.add_argument("--bcrypt-rounds", type=int, help="with --sql: password hash cost (lower is faster to check on a Worker)")
    parser.add_argument("--manager-email", default="jamal@demo.test")
    parser.add_argument("--driver-email", action="append", dest="driver_emails", help="repeat once per driver")
    args = parser.parse_args()

    if args.sql:
        driver_emails = args.driver_emails or [f"driver{n}@demo.test" for n in range(1, DRIVER_COUNT + 1)]
        if args.bcrypt_rounds:
            local.BCRYPT_ROUNDS = args.bcrypt_rounds
        await write_sql(args.sql, args.manager_email, driver_emails, args.password)
        return

    db = local_db()
    db.migrate()
    if args.reset:
        await reset(db, settings.demo_password)
        print("Database reset and seeded.")
    elif await seed_if_empty(db, settings.demo_password):
        print("Database seeded.")
    else:
        print("Database already has data; use --reset to start over.")
    print(f"Orders by status: {await repo.count_orders_by_status(db)}")
    print(f"Database file: {db.path}")


if __name__ == "__main__":
    asyncio.run(main())
