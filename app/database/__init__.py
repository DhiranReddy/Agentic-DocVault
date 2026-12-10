"""Database connection pool and schema migrations."""
from pathlib import Path

import asyncpg

MIGRATIONS = Path(__file__).parent / "migrations"
_pool: asyncpg.Pool | None = None


def _pool_kwargs(dsn: str) -> dict:
    kw = {"min_size": 1, "max_size": 10}
    if "-pooler." in dsn:
        kw["statement_cache_size"] = 0
    return kw


async def migrate(pool: asyncpg.Pool) -> None:
    """Apply numbered migrations in order, exactly once."""
    async with pool.acquire() as conn:
        await conn.execute("select pg_advisory_lock(7313)")
        try:
            await conn.execute("create table if not exists schema_migrations("
                               "version text primary key, applied_at timestamptz default now())")
            done = {r["version"] for r in await conn.fetch("select version from schema_migrations")}
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                if migration.stem not in done:
                    async with conn.transaction():
                        await conn.execute(migration.read_text())
                        await conn.execute(
                            "insert into schema_migrations(version) values($1)", migration.stem)
        finally:
            await conn.execute("select pg_advisory_unlock(7313)")


async def init_pool(dsn: str) -> asyncpg.Pool:
    global _pool
    _pool = await asyncpg.create_pool(dsn, **_pool_kwargs(dsn))
    await migrate(_pool)
    return _pool


def pool() -> asyncpg.Pool:
    assert _pool is not None, "database.init_pool() not called"
    return _pool
