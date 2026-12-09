from pathlib import Path

import asyncpg

MIGRATIONS = Path(__file__).parent / "migrations"
_pool: asyncpg.Pool | None = None


def _pool_kwargs(dsn: str) -> dict:
    kw = {"min_size": 1, "max_size": 10}
    if "-pooler." in dsn:  # Neon's PgBouncer endpoint: asyncpg's prepared-statement cache breaks there
        kw["statement_cache_size"] = 0
    return kw


async def migrate(pool: asyncpg.Pool) -> None:
    """Apply app/migrations/NNN_*.sql in order, each once. Never edit an applied file; add a new one."""
    async with pool.acquire() as conn:
        await conn.execute("select pg_advisory_lock(7313)")  # several instances starting at once
        try:
            await conn.execute("create table if not exists schema_migrations("
                               "version text primary key, applied_at timestamptz default now())")
            done = {r["version"] for r in await conn.fetch("select version from schema_migrations")}
            for f in sorted(MIGRATIONS.glob("*.sql")):
                if f.stem not in done:
                    async with conn.transaction():
                        await conn.execute(f.read_text())
                        await conn.execute("insert into schema_migrations(version) values($1)", f.stem)
        finally:
            await conn.execute("select pg_advisory_unlock(7313)")


async def init_pool(dsn: str) -> asyncpg.Pool:
    global _pool
    _pool = await asyncpg.create_pool(dsn, **_pool_kwargs(dsn))
    await migrate(_pool)
    return _pool


def pool() -> asyncpg.Pool:
    assert _pool is not None, "db.init_pool() not called"
    return _pool
