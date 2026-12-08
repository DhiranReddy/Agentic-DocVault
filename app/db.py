from pathlib import Path

import asyncpg

_pool: asyncpg.Pool | None = None


async def init_pool(dsn: str) -> asyncpg.Pool:
    global _pool
    _pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10)
    await _pool.execute((Path(__file__).parent / "schema.sql").read_text())
    return _pool


def pool() -> asyncpg.Pool:
    assert _pool is not None, "db.init_pool() not called"
    return _pool
