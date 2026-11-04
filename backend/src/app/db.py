"""The only module that talks to the database.

The rest of the app uses four awaitable calls: all / first / run / batch. They
mirror Cloudflare D1 (prepare().run(), .first(), db.batch([...])). Two
backends sit behind them: SQLite for local development and tests, and D1 inside
the Cloudflare Worker. get_db() picks one per request.
"""

import asyncio
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import Request

from app.config import settings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "migrations"  # backend/migrations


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
    """Local SQLite. Every method is awaitable, like the D1 backend."""

    def __init__(self, path: str | Path):
        self.path = str(path)

    def _connect(self) -> sqlite3.Connection:
        # A short-lived connection per call keeps this thread-safe under FastAPI.
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _all(self, sql: str, params: tuple) -> list[dict]:
        with closing(self._connect()) as conn:
            return [dict(row) for row in conn.execute(sql, params)]

    def _batch(self, stmts: list[Stmt]) -> list[Result]:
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

    async def all(self, sql: str, params: tuple = ()) -> list[dict]:
        return await asyncio.to_thread(self._all, sql, params)

    async def first(self, sql: str, params: tuple = ()) -> dict | None:
        rows = await self.all(sql, params)
        return rows[0] if rows else None

    async def run(self, sql: str, params: tuple = ()) -> Result:
        return (await self.batch([Stmt(sql, params)]))[0]

    async def batch(self, stmts: list[Stmt]) -> list[Result]:
        """Run statements in order, all or nothing (like D1's batch)."""
        return await asyncio.to_thread(self._batch, stmts)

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


class D1Database:
    """Cloudflare D1, used inside the Worker. `binding` is env.DB for this request."""

    def __init__(self, binding):
        self.binding = binding

    def _prepare(self, stmt: Stmt):
        prepared = self.binding.prepare(stmt.sql)
        return prepared.bind(*stmt.params) if stmt.params else prepared

    @staticmethod
    def _rows(result) -> list[dict]:
        rows = result.results
        rows = rows.to_py() if hasattr(rows, "to_py") else rows
        return [dict(row) for row in rows]

    async def all(self, sql: str, params: tuple = ()) -> list[dict]:
        try:
            return self._rows(await self._prepare(Stmt(sql, params)).run())
        except Exception as exc:
            raise _translate(exc) from exc

    async def first(self, sql: str, params: tuple = ()) -> dict | None:
        rows = await self.all(sql, params)
        return rows[0] if rows else None

    async def run(self, sql: str, params: tuple = ()) -> Result:
        return (await self.batch([Stmt(sql, params)]))[0]

    async def batch(self, stmts: list[Stmt]) -> list[Result]:
        """D1 runs a batch as one transaction: if a statement fails, none are saved."""
        try:
            raw = await self.binding.batch([self._prepare(stmt) for stmt in stmts])
        except Exception as exc:
            raise _translate(exc) from exc
        return [Result(int(r.meta.changes), r.meta.last_row_id) for r in raw]


def _translate(exc: Exception) -> Exception:
    """A failed constraint, trigger or guard means the data changed under us."""
    if "SQLITE_CONSTRAINT" in str(exc):
        return DatabaseConflict(str(exc))
    return exc


@lru_cache
def local_db() -> Database:
    return Database(settings.database_path)


def get_db(request: Request) -> Database | D1Database:
    """The database for this request: D1 inside the Worker, SQLite otherwise."""
    env = request.scope.get("env")
    if env is not None and getattr(env, "DB", None) is not None:
        return D1Database(env.DB)
    return local_db()
