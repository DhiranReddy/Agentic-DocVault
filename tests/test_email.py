import base64

import httpx
import pytest

from app import main
from app.services import saving
from app.channels import Incoming
from tests.fakes import FakeChat

AUTH = {"Authorization": "Basic " + base64.b64encode(b"postmark:pmsecret").decode()}


@pytest.fixture
async def user(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1)", uid)
    main._hits.clear()
    return uid


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


@pytest.fixture
def chats(monkeypatch):
    made = {}

    def chat_for(channel, external_id):
        return made.setdefault((channel, external_id), FakeChat())
    monkeypatch.setattr(main, "chat_for", chat_for)
    return made


@pytest.fixture
def saved(monkeypatch):
    calls = []

    async def fake_save(user_id, msg, chat):
        calls.append((user_id, msg, await chat.download(msg.file_ref)))
        await chat.send_text(f"Saved: {msg.file_name}")
    monkeypatch.setattr(saving, "save_incoming_file", fake_save)
    return calls


async def _address(chat_text="/email"):
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1", text=chat_text), chat)
    return chat.texts[0].split("Forward documents to ")[1].split(" ")[0]


def _payload(address, attachments, message_id="m1", subject="Your December bill"):
    return {"MessageID": message_id, "Subject": subject, "From": "billing@tsspdcl.in",
            "MailboxHash": address.split("+")[1].split("@")[0],
            "Attachments": [{"Name": n, "ContentType": t, "Content": base64.b64encode(b).decode(), "ContentID": cid}
                            for n, t, b, cid in attachments]}


async def test_email_command_gives_stable_personal_address(user):
    a = await _address()
    assert a.startswith("abc123+") and a.endswith("@inbound.postmarkapp.com")
    assert await _address() == a
    assert await _address("/email new") != a


async def test_attachments_saved_and_inline_images_skipped(user, client, chats, saved):
    body = _payload(await _address(), [("bill.pdf", "application/pdf", b"%PDF-1", ""),
                                       ("logo.png", "image/png", b"\x89PNG", "logo@x")])
    r = await client.post("/webhooks/email", json=body, headers=AUTH)
    assert r.status_code == 200
    assert [(u, m.file_name, m.mime, m.caption, data) for u, m, data in saved] == [
        (user, "bill.pdf", "application/pdf", "Your December bill", b"%PDF-1")]
    assert chats[("telegram", "42")].texts == ["Saved: bill.pdf"]


async def test_bad_auth_403(user, client, saved):
    body = _payload(await _address(), [("bill.pdf", "application/pdf", b"%PDF", "")])
    r = await client.post("/webhooks/email", json=body,
                          headers={"Authorization": "Basic " + base64.b64encode(b"postmark:wrong").decode()})
    assert r.status_code == 403 and saved == []


async def test_retry_processed_once_and_unknown_address_ignored(user, client, chats, saved):
    body = _payload(await _address(), [("bill.pdf", "application/pdf", b"%PDF", "")])
    for _ in range(2):
        await client.post("/webhooks/email", json=body, headers=AUTH)
    stranger = {**body, "MessageID": "m2", "MailboxHash": "nobody"}
    assert (await client.post("/webhooks/email", json=stranger, headers=AUTH)).status_code == 200
    assert len(saved) == 1


async def test_rotated_address_stops_working(user, client, chats, saved):
    old = await _address()
    await _address("/email new")
    await client.post("/webhooks/email", json=_payload(old, [("a.pdf", "application/pdf", b"%PDF", "")]), headers=AUTH)
    assert saved == []


async def test_email_without_attachments_explained(user, client, chats, saved):
    await client.post("/webhooks/email", json=_payload(await _address(), []), headers=AUTH)
    assert chats[("telegram", "42")].texts == [
        "Got your email \"Your December bill\" but it had no attachments to save."]


async def test_features_not_configured_say_so(user, monkeypatch):
    import dataclasses
    blank = dataclasses.replace(main.settings, postmark_inbound_address="", google_api_key="")
    monkeypatch.setattr(main, "settings", blank)
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1", text="/email"), chat)
    await main.handle(Incoming("telegram", "42", "2", text="/import"), chat)
    assert chat.texts == ["Email forwarding isn't set up on this server yet.",
                          "Importing from Drive isn't set up on this server yet."]
