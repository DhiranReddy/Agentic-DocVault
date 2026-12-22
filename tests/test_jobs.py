import asyncio
import dataclasses

from app import main
from app.channels import Incoming
from app.services import jobs


async def test_job_lost_with_its_process_is_retried_then_abandoned(db):
    ran = []

    async def runner(kind, payload):
        ran.append((kind, payload))

    # a job whose process died before finishing: its lease has run out
    await jobs.enqueue("chat", {"text": "bill"})
    await db.execute("update jobs set locked_until = now() - interval '1 second'")
    assert await jobs.recover(runner) == 1
    assert ran == [("chat", {"text": "bill"})]
    assert await db.fetchval("select count(*) from jobs") == 0

    await jobs.enqueue("chat", {"text": "again"})
    await db.execute("update jobs set locked_until = now() - interval '1 second', attempts = $1", jobs.MAX_ATTEMPTS)
    assert await jobs.recover(runner) == 0
    assert len(ran) == 1 and await db.fetchval("select count(*) from jobs") == 0


async def test_leased_job_is_not_retried_and_failed_job_is_not_repeated(db):
    async def boom(kind, payload):
        raise RuntimeError("handler bug")

    await jobs.enqueue("chat", {})
    assert await jobs.recover(boom) == 0  # still leased to the process running it
    job_id = await db.fetchval("select id from jobs")
    await jobs.run(job_id, "chat", {}, boom)
    assert await db.fetchval("select count(*) from jobs") == 0


async def test_running_job_keeps_its_lease(db, monkeypatch):
    monkeypatch.setattr(jobs, "HEARTBEAT_SECONDS", 0.01)
    retried = []

    async def other(kind, payload):
        retried.append(kind)

    async def slow_import(kind, payload):
        await db.execute("update jobs set locked_until = now() - interval '1 second'")  # time has passed
        await asyncio.sleep(0.1)
        assert await jobs.recover(other) == 0  # renewed, so not mistaken for a lost job

    job_id = await jobs.enqueue("import", {})
    await jobs.run(job_id, "import", {}, slow_import)
    assert retried == [] and await db.fetchval("select count(*) from jobs") == 0


async def test_recovered_chat_job_reaches_handler(db, monkeypatch):
    handled = []

    async def fake(msg, chat):
        handled.append(msg)
    monkeypatch.setattr(main, "handle", fake)
    msg = Incoming("telegram", "42", "7", text="electricity bill")
    await jobs.enqueue("chat", dataclasses.asdict(msg))
    await db.execute("update jobs set locked_until = now() - interval '1 second'")
    await jobs.recover(main._run_job)
    assert handled == [msg]
