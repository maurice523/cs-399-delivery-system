"""Run the app's async functions from plain (non-async) tests.

`repo`, `services` and `seed` here look like the real modules, but calling an
async function runs it to completion. Functions that are not async (such as the
repo functions that only build SQL statements) are passed through unchanged.
"""

import asyncio
import functools
import inspect

from app import repo as _repo
from app import seed as _seed
from app import services as _services


def run(coro):
    return asyncio.run(coro)


class _SyncModule:
    def __init__(self, module):
        self._module = module

    def __getattr__(self, name):
        attr = getattr(self._module, name)
        if inspect.iscoroutinefunction(attr):

            @functools.wraps(attr)
            def call(*args, **kwargs):
                return asyncio.run(attr(*args, **kwargs))

            return call
        return attr


repo = _SyncModule(_repo)
services = _SyncModule(_services)
seed_module = _SyncModule(_seed)


class _SyncDb:
    """A database seen from a plain test: all / first / run / batch just return their result."""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        attr = getattr(self._db, name)
        if inspect.iscoroutinefunction(attr):
            return lambda *args, **kwargs: asyncio.run(attr(*args, **kwargs))
        return attr


def sync_db(db):
    return _SyncDb(db)
