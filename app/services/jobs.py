"""Durable background jobs: work is stored before it runs, so a restart doesn't lose it."""
import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from app.core.logging import event
from app.database import pool

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
LEASE = "10 minutes"  # a job whose lease isn't renewed for this long is assumed lost with its process
HEARTBEAT_SECONDS = 60.0
Runner = Callable[[str, dict], Awaitable[None]]


async def enqueue(kind: str, payload: dict, user_id: int | None = None) -> int:
    """Store a job already leased to the caller, who should run it right away with run()."""
    return await pool().fetchval(
        f"insert into jobs(kind, user_id, payload, locked_until) values($1, $2, $3::jsonb, now() + interval '{LEASE}') "
        "returning id", kind, user_id, json.dumps(payload))


async def _keep_leased(job_id: int) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            await pool().execute(f"update jobs set locked_until = now() + interval '{LEASE}' where id=$1", job_id)
        except Exception:
            event(log, logging.WARNING, "job_lease_renewal_failed", exc_info=True)


async def run(job_id: int, kind: str, payload: dict, runner: Runner) -> None:
    heartbeat = asyncio.create_task(_keep_leased(job_id))
    try:
        await runner(kind, payload)
    except Exception:
        # Handlers report their own failures to the user; retrying could repeat replies.
        event(log, logging.ERROR, "job_failed", reason=kind, exc_info=True)
    finally:
        heartbeat.cancel()
    await pool().execute("delete from jobs where id=$1", job_id)


async def recover(runner: Runner, limit: int = 20) -> int:
    """Re-run jobs whose process died. Returns how many were retried."""
    abandoned = await pool().fetch(
        "delete from jobs where locked_until < now() and attempts >= $1 returning kind", MAX_ATTEMPTS)
    for r in abandoned:
        event(log, logging.ERROR, "job_abandoned", reason=r["kind"])
    retried = 0
    while retried < limit:
        # claim one at a time, so jobs waiting their turn aren't leased (and expiring) meanwhile
        r = await pool().fetchrow(
            f"update jobs set attempts = attempts + 1, locked_until = now() + interval '{LEASE}' "
            "where id = (select id from jobs where locked_until < now() and attempts < $1 "
            "order by id limit 1 for update skip locked) "
            "returning id, kind, payload", MAX_ATTEMPTS)
        if r is None:
            break
        event(log, logging.WARNING, "job_retried", reason=r["kind"])
        await run(r["id"], r["kind"], json.loads(r["payload"]), runner)
        retried += 1
    return retried
