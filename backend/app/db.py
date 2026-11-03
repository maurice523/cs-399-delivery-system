"""The only module that talks to the database.

The rest of the app uses four calls: all / first / run / batch. They mirror
Cloudflare D1 (prepare().all(), .first(), .run(), db.batch([...])), so moving
to D1 later means rewriting this file and nothing else.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from app.config import settings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


class ConflictError(Exception):
    """The action can't happen in the current state. Nothing was saved."""


class DatabaseConflict(ConflictError):
    """A database rule (constraint, trigger or guard) refused the write.

    Usually means the data changed after we read it. The message is SQLite's own
    wording, so the API shows a generic one instead.
    """


@dataclass(frozen=True)
class Stmt:
    sql: str
    params: tuple = ()


@dataclass(frozen=True)
class Result:
    changes: int
    last_row_id: int | None


def now_iso() -> str:
    return to_iso(datetime.now(timezone.utc))


def to_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)

    def _connect(self) -> sqlite3.Connection:
        # A short-lived connection per call keeps this thread-safe under FastAPI.
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def all(self, sql: str, params: tuple = ()) -> list[dict]:
        with closing(self._connect()) as conn:
            return [dict(row) for row in conn.execute(sql, params)]

    def first(self, sql: str, params: tuple = ()) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def run(self, sql: str, params: tuple = ()) -> Result:
        return self.batch([Stmt(sql, params)])[0]

    def batch(self, stmts: list[Stmt]) -> list[Result]:
        """Run statements in order, all or nothing (like D1's batch)."""
        with closing(self._connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                results = []
                for stmt in stmts:
                    cur = conn.execute(stmt.sql, stmt.params)
                    results.append(Result(cur.rowcount, cur.lastrowid))
                conn.execute("COMMIT")
                return results
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK")
                raise DatabaseConflict(str(exc)) from exc
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def migrate(self) -> list[str]:
        """Apply migrations/*.sql not applied yet. Tracks them in d1_migrations,
        the same table wrangler uses, so local and D1 stay in step."""
        applied_now = []
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS d1_migrations ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " name TEXT UNIQUE,"
                " applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)"
            )
            applied = {row["name"] for row in conn.execute("SELECT name FROM d1_migrations")}
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if path.name in applied:
                    continue
                name = path.name.replace("'", "''")
                try:
                    conn.executescript(
                        f"BEGIN;\n{path.read_text()}\n"
                        f"INSERT INTO d1_migrations (name) VALUES ('{name}');\nCOMMIT;"
                    )
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
                applied_now.append(path.name)
        return applied_now


@lru_cache
def get_db() -> Database:
    return Database(settings.database_path)
