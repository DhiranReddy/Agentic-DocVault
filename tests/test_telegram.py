import httpx
import pytest
import respx

from app import agent, auth, drive, main, saving
from app.channels import Incoming, telegram
from tests.fakes import FakeChat

API = "https://api.telegram.org/botTT"


def _update(uid=1, chat_type="private", **message):
    return {"update_id": uid, "message": {"message_id": 5, "chat": {"id": 42, "type": chat_type}, **message}}


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    main._hits.clear()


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
    assert telegram.parse(_update(sticker={"file_id": "x"})) is None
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
    async def fake_agent(user_id, text, chat):
        return f"agent:{user_id}:{text}"
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    await main.handle(_text("electricity bill"), chat)
    assert chat.texts == [f"agent:{linked_user}:electricity bill"]


async def test_file_saved_with_ack_first(linked_user, monkeypatch):
    saved = []

    async def fake_save(user_id, msg, chat):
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
    async def fake_agent(user_id, text, chat):
        return "ok"
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    for i in range(31):
        await main.handle(_text("hi", str(i)), chat)
    assert chat.texts[:30] == ["ok"] * 30
    assert chat.texts[30] == "Slow down a little, try again in a minute."


async def test_drive_disconnected_during_fetch_sends_reconnect(linked_user, monkeypatch):
    async def fake_agent(user_id, text, chat):
        raise drive.DriveAuthError("invalid_grant")
    monkeypatch.setattr(agent, "run_agent", fake_agent)
    chat = FakeChat()
    await main.handle(_text("bill"), chat)
    assert chat.texts[0].startswith("Your Drive got disconnected, reconnect here: https://docvault.test/")


async def test_unexpected_error_gets_generic_reply(linked_user, monkeypatch):
    async def fake_agent(user_id, text, chat):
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
    assert deleted == [linked_user]
    assert chat.texts == ["Done. Your DocVault account is deleted; your files are still in your Drive."]


async def test_linked_notification_goes_to_channel(monkeypatch):
    sent = []

    class Rec(FakeChat):
        def __init__(self, ext):
            super().__init__()
            sent.append((ext, self))
    monkeypatch.setitem(main.CHATS, "telegram", Rec)
    await main.notify_linked("telegram", "42")
    assert sent[0][0] == "42" and sent[0][1].texts[0].startswith("Connected!")
