from datetime import date, timedelta

import httpx
import pytest

from app.services import docs, reminders
from app import main
from app.channels import Incoming
from tests.fakes import FakeChat

TODAY = date(2026, 12, 8)


@pytest.fixture
async def user(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1)", uid)
    return uid


@pytest.fixture
def chats():
    made = {}

    def chat_for(channel, external_id):
        return made.setdefault((channel, external_id), FakeChat())
    chat_for.made = made
    return chat_for


async def _doc(u, title, days_left, doc_type="id", sha=None):
    return await docs.insert_doc(
        u, drive_file_id="d", title=title, mime="application/pdf", size=1, sha256=sha or title, doc_type=doc_type,
        doc_date=None, issuer="", summary="", keywords="", content_text="", source_channel="telegram",
        expires_on=TODAY + timedelta(days=days_left) if days_left is not None else None)


async def test_reminds_at_30_7_1_days_once_each(user, chats):
    await _doc(user, "Passport", 30)
    await _doc(user, "Electricity Bill", 1, doc_type="bill")
    await _doc(user, "Insurance", 5)        # inside the 7-day window
    await _doc(user, "Visa", 45)            # too far
    await _doc(user, "Old Ticket", -2)      # already past
    await _doc(user, "No Date", None)
    assert await reminders.run(TODAY, chats) == 3
    texts = chats.made[("telegram", "42")].texts
    assert "Reminder: your Passport expires on 7 Jan 2027 (in 30 days)." in texts
    assert "Reminder: your Electricity Bill is due on 9 Dec 2026 (tomorrow)." in texts
    assert "Reminder: your Insurance expires on 13 Dec 2026 (in 5 days)." in texts
    assert await reminders.run(TODAY, chats) == 0  # same day: nothing new
    # Insurance (5 days) already got its 7-day reminder, and the 30-day one was skipped, never sent late
    assert await reminders.run(TODAY + timedelta(days=4), chats) == 1  # Insurance at 1 day


async def test_reminders_off(user, chats, db):
    await _doc(user, "Passport", 7)
    chat = FakeChat()
    main._hits.clear()
    await main.handle(Incoming("telegram", "42", "1", text="/reminders off"), chat)
    assert chat.texts == [main.REMINDERS_OFF]
    assert await reminders.run(TODAY, chats) == 0
    await main.handle(Incoming("telegram", "42", "2", text="/reminders on"), chat)
    assert await reminders.run(TODAY, chats) == 1


async def test_goes_to_most_recently_used_chat(user, chats, db):
    await db.execute("insert into chat_identities(channel, external_id, user_id, last_seen_at) "
                     "values('telegram','43',$1, now() + interval '1 hour')", user)
    await _doc(user, "Passport", 7)
    await reminders.run(TODAY, chats)
    assert chats.made[("telegram", "43")].texts and ("telegram", "42") not in chats.made


async def test_whatsapp_outside_24h_without_template_falls_back(user, chats, db):
    await db.execute("insert into chat_identities(channel, external_id, user_id, last_seen_at) "
                     "values('whatsapp','9199',$1, now() + interval '1 hour')", user)
    await db.execute("update chat_identities set last_seen_at = now() - interval '2 days'")
    await _doc(user, "Passport", 7)
    assert await reminders.run(TODAY, chats) == 1
    assert ("whatsapp", "9199") not in chats.made
    assert chats.made[("telegram", "42")].texts


async def test_whatsapp_only_user_without_template_not_marked_sent(db, chats):
    uid = await db.fetchval("insert into users(google_sub) values('w') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id, last_seen_at) "
                     "values('whatsapp','9199',$1, now() - interval '2 days')", uid)
    await _doc(uid, "Passport", 7)
    assert await reminders.run(TODAY, chats) == 0
    assert await db.fetchval("select count(*) from reminders_sent") == 0


async def test_message_updates_last_seen(user, db, monkeypatch):
    from app.services import agent
    await db.execute("update chat_identities set last_seen_at = now() - interval '3 days'")

    async def fake_agent(u, t, c, **kwargs):
        return "ok"
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    main._hits.clear()
    await main.handle(Incoming("telegram", "42", "1", text="hi"), FakeChat())
    assert await db.fetchval("select last_seen_at > now() - interval '1 minute' from chat_identities")


async def test_cron_endpoint_requires_secret(db, monkeypatch):
    ran = []

    async def fake_run(today, chat_for):
        ran.append(today)
        return 2
    monkeypatch.setattr(reminders, "run", fake_run)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
        assert (await c.post("/cron/daily", headers={"X-Cron-Secret": "wrong"})).status_code == 403
        r = await c.post("/cron/daily", headers={"X-Cron-Secret": "cronsecret"})
    assert r.status_code == 200 and r.json() == {"reminders_sent": 2}
    assert len(ran) == 1
