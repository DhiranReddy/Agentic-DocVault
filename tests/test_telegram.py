import httpx
import pytest
import respx

from app.services import agent, auth, saving
from app.integrations import drive
from app import main
from app.channels import Incoming, chunks, telegram
from tests.fakes import FakeChat

API = "https://api.telegram.org/botTT"


def _update(uid=1, chat_type="private", **message):
    return {"update_id": uid, "message": {"message_id": 5, "chat": {"id": 42, "type": chat_type}, **message}}


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


@pytest.fixture
async def linked_user(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1)", uid)
    return uid


@pytest.fixture
def handled(monkeypatch):
    calls = []

    async def fake(msg, chat):
        calls.append(msg)
    monkeypatch.setattr(main, "handle", fake)
    return calls


# ---- parsing ----

def test_parse_text_document_photo():
    m = telegram.parse(_update(text="electricity bill"))
    assert (m.channel, m.external_id, m.update_id, m.text) == ("telegram", "42", "1", "electricity bill")
    d = telegram.parse(_update(document={"file_id": "D", "file_name": "bill.pdf", "mime_type": "application/pdf",
                                         "file_size": 10}, caption="dec"))
    assert (d.file_ref, d.file_name, d.mime, d.file_size, d.caption) == ("D", "bill.pdf", "application/pdf", 10, "dec")


def test_parse_photo_picks_largest():
    p = telegram.parse(_update(photo=[{"file_id": "s", "width": 90, "height": 90, "file_size": 1},
                                      {"file_id": "L", "width": 1280, "height": 960, "file_size": 99},
                                      {"file_id": "m", "width": 320, "height": 240, "file_size": 9}]))
    assert (p.file_ref, p.file_name, p.mime, p.file_size) == ("L", "photo.jpg", "image/jpeg", 99)


def test_group_messages_and_other_updates_ignored():
    assert telegram.parse(_update(chat_type="group", text="hi")) is None
    assert telegram.parse({"update_id": 3, "my_chat_member": {}}) is None
    assert telegram.parse({"update_id": 2, "edited_message": {}}) is None


# ---- Telegram API calls ----

@respx.mock
async def test_telegram_chat_send_and_download():
    sm = respx.post(f"{API}/sendMessage").respond(json={"ok": True})
    sd = respx.post(f"{API}/sendDocument").respond(json={"ok": True})
    respx.get(f"{API}/getFile").respond(json={"ok": True, "result": {"file_path": "documents/f.pdf"}})
    respx.get("https://api.telegram.org/file/botTT/documents/f.pdf").respond(content=b"PDF")
    chat = telegram.TelegramChat("42")
    await chat.send_text("hi")
    await chat.send_file("Bill.pdf", b"PDF", "application/pdf")
    assert await chat.download("D") == b"PDF"
    assert sm.calls[0].request.content == b'{"chat_id":"42","text":"hi"}'
    body = sd.calls[0].request.content
    assert b'filename="Bill.pdf"' in body and b"PDF" in body and b'name="chat_id"' in body



def test_long_replies_are_split_under_the_message_limit():
    text = "\n".join(f"{i}. Electricity Bill {i:04d}" for i in range(400))  # ~10k chars
    parts = chunks(text)
    assert len(parts) > 1 and all(len(p) <= 4096 for p in parts)
    assert "\n".join(parts) == text  # split at line breaks, nothing lost
    assert chunks("x" * 5000) == ["x" * 4096, "x" * 904] and chunks("hi") == ["hi"]

# ---- webhook ----

async def test_rejects_bad_secret(client, handled):
    r = await client.post("/webhooks/telegram", json=_update(text="hi"),
                          headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
    assert r.status_code == 403
    assert handled == []


async def test_duplicate_update_processed_once(db, client, handled):
    for _ in range(2):
        r = await client.post("/webhooks/telegram", json=_update(uid=7, text="hi"),
                              headers={"X-Telegram-Bot-Api-Secret-Token": "whsec"})
        assert r.status_code == 200
    assert [m.update_id for m in handled] == ["7"]


# ---- handle ----

def _text(t, uid="1"):
    return Incoming(channel="telegram", external_id="42", update_id=uid, text=t)


async def test_unlinked_user_gets_sign_in_link(db):
    chat = FakeChat()
    await main.handle(_text("hi"), chat)
    assert "Connect here: https://docvault.test/auth/google/start?t=" in chat.texts[0]
    assert "the files stay in your Drive" in chat.texts[0]


async def test_text_goes_to_agent_and_reply_sent(linked_user, monkeypatch):
    async def fake_agent(user_id, text, chat, **kwargs):
        return f"agent:{user_id}:{text}"
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    await main.handle(_text("electricity bill"), chat)
    assert chat.texts == [f"agent:{linked_user}:electricity bill"]


async def test_file_saved_with_ack_first(linked_user, monkeypatch):
    saved = []

    async def fake_save(user_id, msg, chat, location=""):
        saved.append(msg.file_ref)
        await chat.send_text("Saved: X")
    monkeypatch.setattr(saving, "save_incoming_file", fake_save)
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1", file_ref="D", file_size=1000), chat)
    assert chat.texts == ["Got it, saving…", "Saved: X"]
    assert saved == ["D"]


async def test_oversized_file_refused(linked_user, monkeypatch):
    async def boom(*a):
        raise AssertionError("must not save")
    monkeypatch.setattr(saving, "save_incoming_file", boom)
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1", file_ref="D", file_size=25 * 1024 * 1024), chat)
    assert chat.texts == ["That file is over 20 MB, I can't take it yet."]


async def test_rate_limit_31st_message(linked_user, monkeypatch):
    async def fake_agent(user_id, text, chat, **kwargs):
        return "ok"
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    for i in range(31):
        await main.handle(_text("hi", str(i)), chat)
    assert chat.texts[:30] == ["ok"] * 30
    assert chat.texts[30] == "Slow down a little, try again in a minute."


async def test_drive_disconnected_during_fetch_sends_reconnect(linked_user, monkeypatch):
    async def fake_agent(user_id, text, chat, **kwargs):
        raise drive.DriveAuthError("invalid_grant")
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    await main.handle(_text("bill"), chat)
    assert chat.texts[0].startswith("Your Drive got disconnected, reconnect here: https://docvault.test/")


async def test_unexpected_error_gets_generic_reply(linked_user, monkeypatch):
    async def fake_agent(user_id, text, chat, **kwargs):
        raise RuntimeError("llm down")
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    await main.handle(_text("bill"), chat)
    assert chat.texts == ["Something went wrong on my side, please try again in a bit."]


async def test_delete_account(db, linked_user, monkeypatch):
    deleted = []

    async def fake_delete(user_id):
        deleted.append(user_id)
    monkeypatch.setattr(auth, "delete_account", fake_delete)
    chat = FakeChat()
    await main.handle(_text("/deleteaccount"), chat)
    assert deleted == [] and chat.texts == [main.DELETE_ASK]  # asks first
    chat = FakeChat()
    await main.handle(_text("/deleteaccount confirm"), chat)
    assert deleted == [linked_user]
    assert chat.texts == ["Done. Your DocVault account is deleted; your files are still in your Drive."]


async def test_link_code_links_sending_chat(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    code = await auth.create_link_code(uid)
    chat = FakeChat()
    await main.handle(_text(f"/start link_{code}"), chat)
    assert await auth.user_for_identity("telegram", "42") == uid
    assert chat.texts == [main.CONNECTED]


async def test_phished_link_does_not_link_attacker(db, monkeypatch):
    """Attacker gets a link for their chat (666) and tricks the victim into signing in with it."""
    async def fake_exchange(code):
        return {"access_token": "a", "refresh_token": "r", "scope": "openid email https://www.googleapis.com/auth/drive.file",
                "id_token": "x." + __import__("base64").urlsafe_b64encode(b'{"sub":"victim"}').decode().rstrip("=") + ".s"}
    monkeypatch.setattr(auth, "_exchange_code", fake_exchange)
    attacker = Incoming("telegram", "666", "1", text="hi")
    attacker_chat = FakeChat()
    await main.handle(attacker, attacker_chat)
    token = attacker_chat.texts[0].split("?t=")[1]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
        page = (await c.get("/auth/google/callback", params={"code": "c", "state": token})).text
    assert await auth.user_for_identity("telegram", "666") is None
    code = page.split("start=link_")[1].split('"')[0]
    # the victim's own chat finishes the flow; the attacker's chat stays unlinked
    await main.handle(_text(f"/start link_{code}"), FakeChat())
    victim = await db.fetchval("select id from users where google_sub='victim'")
    assert await auth.user_for_identity("telegram", "42") == victim
    assert await auth.user_for_identity("telegram", "666") is None


async def test_used_or_expired_code_gets_fresh_link(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    code = await auth.create_link_code(uid)
    await auth.redeem_link_code(code)
    chat = FakeChat()
    await main.handle(_text(f"link_{code}"), chat)
    assert await auth.user_for_identity("telegram", "42") is None
    assert chat.texts[0].startswith("That code expired or was already used. Connect here: https://docvault.test/")


async def test_two_chat_apps_share_one_vault(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    for channel, ext in [("telegram", "42"), ("whatsapp", "9199")]:
        await main.handle(Incoming(channel, ext, "1", text=f"link_{await auth.create_link_code(uid)}"), FakeChat())
    assert await auth.user_for_identity("telegram", "42") == uid == await auth.user_for_identity("whatsapp", "9199")


def test_bot_token_not_logged():
    import logging
    # httpx logs full request URLs at INFO, and Telegram puts the bot token in the URL
    assert logging.getLogger("httpx").level >= logging.WARNING  # set explicitly; root level differs under pytest


def test_unsupported_media_parsed_as_empty_message():
    m = telegram.parse(_update(voice={"file_id": "v"}))
    assert (m.text, m.file_ref) == (None, None)


async def test_unsupported_media_gets_explanation(linked_user):
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1"), chat)
    assert chat.texts == [main.UNSUPPORTED]


async def test_file_before_connecting_asks_to_resend(db):
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1", file_ref="D", file_size=10), chat)
    assert chat.texts[0].endswith("Then send your document again.")


async def test_unlinked_chat_spam_is_capped_and_reuses_link(db):
    chat = FakeChat()
    for i in range(8):
        await main.handle(_text("hi", str(i)), chat)
    assert len(chat.texts) == main.UNLINKED_LIMIT
    assert len({t.split("?t=")[1] for t in chat.texts}) == 1
    assert await db.fetchval("select count(*) from link_tokens") == 1


async def test_connect_command_sends_fresh_link_to_linked_user(linked_user):
    chat = FakeChat()
    await main.handle(_text("/connect"), chat)
    assert chat.texts[0].startswith("Connect or reconnect Google Drive here: https://docvault.test/auth/google/start?t=")
