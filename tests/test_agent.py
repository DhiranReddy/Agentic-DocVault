import json

import pytest

from app.services import agent, docs
from app.integrations import drive, llm
from tests.fakes import FakeChat, FakeLLM


@pytest.fixture(autouse=True)
def _clear_pending():
    agent._pending_delete.clear()


@pytest.fixture
async def users(db):
    a = await db.fetchval("insert into users(google_sub) values('a') returning id")
    b = await db.fetchval("insert into users(google_sub) values('b') returning id")
    return a, b


async def _doc(u, title, sha, content="secret content text"):
    return await docs.insert_doc(
        u, drive_file_id=f"drv-{sha}", title=title, mime="application/pdf", size=1, sha256=sha, doc_type="bill",
        doc_date=None, issuer="TSSPDCL", summary="Dec bill", keywords="", content_text=content,
        source_channel="telegram")


@pytest.fixture
def fake_drive(monkeypatch):
    state = {"trashed": [], "renamed": [], "moved": [], "shared": []}

    async def download(u, file_id):
        return b"bytes-of-" + file_id.encode()

    async def trash(u, file_id):
        state["trashed"].append(file_id)

    async def rename(u, file_id, name):
        state["renamed"].append((file_id, name))

    async def ensure_location(u, location):
        return location, "folder-" + location.replace("/", "-")

    async def move_file(u, file_id, location):
        state["moved"].append((file_id, location))

    async def share_file(u, file_id, email, role):
        state["shared"].append((file_id, email, role))
        return "https://drive.google.com/file/d/test/view"

    monkeypatch.setattr(drive, "download", download)
    monkeypatch.setattr(drive, "trash", trash)
    monkeypatch.setattr(drive, "rename", rename)
    monkeypatch.setattr(drive, "ensure_location", ensure_location)
    monkeypatch.setattr(drive, "move_file", move_file)
    monkeypatch.setattr(drive, "share_file", share_file)
    return state


def _llm(monkeypatch, replies, **kw):
    fake = FakeLLM(replies, **kw)
    monkeypatch.setattr(llm, "client", lambda: fake)
    return fake


def _tool_results(fake):
    return [m["content"] for req in fake.sent for m in req["messages"] if m["role"] == "tool"]


async def test_fetch_sends_matching_doc(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    fake = _llm(monkeypatch, [[("search_docs", {"query": "electricity bill"})],
                              [("send_doc", {"doc_id": d.id})], "Here's your bill"])
    chat = FakeChat()
    assert await agent.run_agent(a, "electricity bill", chat) == "Here's your bill"
    assert chat.sent_files == [("Electricity Bill.pdf", b"bytes-of-drv-x", "application/pdf")]
    assert json.loads(_tool_results(fake)[0])["results"][0]["title"] == "Electricity Bill"
    assert await docs.recent_chat(a) == [("user", "electricity bill"), ("assistant", "Here's your bill")]


async def test_tool_results_never_contain_content_text(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    fake = _llm(monkeypatch, [[("search_docs", {"query": "bill"}), ("list_recent", {})], "ok"])
    await agent.run_agent(a, "bill", FakeChat())
    results = _tool_results(fake)
    assert len(results) == 2
    assert all("secret content text" not in r and "drv-x" not in r for r in results)


async def test_cannot_touch_other_users_doc(users, fake_drive, monkeypatch):
    a, b = users
    theirs = await _doc(b, "Their Passport", "p")
    fake = _llm(monkeypatch, [[("send_doc", {"doc_id": theirs.id}), ("rename_doc", {"doc_id": theirs.id, "new_title": "x"}),
                               ("delete_doc", {"doc_id": theirs.id})], "done"])
    chat = FakeChat()
    await agent.run_agent(a, "send doc", chat)
    assert chat.sent_files == []
    assert all(json.loads(r) == {"error": "not found"} for r in _tool_results(fake))
    assert fake_drive["renamed"] == [] and a not in agent._pending_delete


async def test_delete_requires_yes(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    fake = _llm(monkeypatch, [[("delete_doc", {"doc_id": d.id})]])
    assert await agent.run_agent(a, "delete my electricity bill", FakeChat()) == "Delete Electricity Bill? (yes/no)"
    assert await docs.get_doc(a, d.id) is not None
    calls_before = len(fake.sent)
    assert await agent.run_agent(a, " Yes ", FakeChat()) == "Deleted Electricity Bill."
    assert len(fake.sent) == calls_before
    assert await docs.get_doc(a, d.id) is None
    assert fake_drive["trashed"] == ["drv-x"]


async def test_delete_cancelled_by_other_text(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    _llm(monkeypatch, [[("delete_doc", {"doc_id": d.id})], "Okay, kept it."])
    await agent.run_agent(a, "delete it", FakeChat())
    await agent.run_agent(a, "no", FakeChat())
    assert await docs.get_doc(a, d.id) is not None
    assert fake_drive["trashed"] == []
    assert a not in agent._pending_delete


async def test_rename_updates_db_and_drive(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    _llm(monkeypatch, [[("rename_doc", {"doc_id": d.id, "new_title": "Power Bill Dec"})], "Renamed."])
    await agent.run_agent(a, "rename it to Power Bill Dec", FakeChat())
    assert (await docs.get_doc(a, d.id)).title == "Power Bill Dec"
    assert fake_drive["renamed"][0][0] == "drv-x"
    assert fake_drive["renamed"][0][1].endswith(" Power Bill Dec - TSSPDCL.pdf")


async def test_loop_capped_at_5_rounds(users, fake_drive, monkeypatch):
    a, _ = users
    fake = _llm(monkeypatch, [[("list_recent", {})]], repeat_last=True)
    assert await agent.run_agent(a, "hm", FakeChat()) == "I couldn't finish that, try asking more specifically."
    assert len(fake.sent) == 5


async def test_history_limited_to_10_turns(users, fake_drive, monkeypatch):
    a, _ = users
    for i in range(12):
        await docs.add_chat_message(a, "user" if i % 2 == 0 else "assistant", f"m{i}")
    fake = _llm(monkeypatch, ["hi"])
    await agent.run_agent(a, "new", FakeChat())
    msgs = fake.sent[0]["messages"]
    assert msgs[0]["role"] == "system"
    assert [m["content"] for m in msgs[1:]] == [f"m{i}" for i in range(2, 12)] + ["new"]
    assert {t["function"]["name"] for t in fake.sent[0]["tools"]} == {
        "search_docs", "send_doc", "read_doc", "list_recent", "rename_doc", "delete_doc",
        "save_bundle", "send_bundle", "list_bundles", "move_doc", "share_doc", "email_doc"}


async def test_delete_confirmation_text_comes_from_code(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    # the model would ask about something else; the question must still name the doc that "yes" deletes
    fake = _llm(monkeypatch, [[("delete_doc", {"doc_id": d.id})], "Shall I also send your passport? (yes/no)"])
    assert await agent.run_agent(a, "delete my bill", FakeChat()) == "Delete Electricity Bill? (yes/no)"
    assert len(fake.sent) == 1


async def test_yes_with_punctuation_confirms_delete(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    _llm(monkeypatch, [[("delete_doc", {"doc_id": d.id})]])
    await agent.run_agent(a, "delete it", FakeChat())
    assert await agent.run_agent(a, "Yes!", FakeChat()) == "Deleted Electricity Bill."


async def test_doc_removed_in_drive_is_dropped_from_vault(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")

    async def gone(u, file_id):
        raise drive.DriveFileGone(file_id)
    monkeypatch.setattr(drive, "download", gone)
    fake = _llm(monkeypatch, [[("send_doc", {"doc_id": d.id})], "It's gone"])
    chat = FakeChat()
    await agent.run_agent(a, "bill", chat)
    assert chat.sent_files == []
    assert "no longer in" in json.loads(_tool_results(fake)[0])["error"]
    assert await docs.get_doc(a, d.id) is None


async def test_read_doc_answers_and_attaches_doc(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Car Insurance", "x", content="Policy number P-99881 valid till 2027")
    fake = _llm(monkeypatch, [[("search_docs", {"query": "insurance"})], [("read_doc", {"doc_id": d.id})],
                              "Your policy number is P-99881."])
    chat = FakeChat()
    assert await agent.run_agent(a, "what's my car insurance policy number?", chat) == "Your policy number is P-99881."
    read = json.loads(fake.sent[-1]["messages"][-1]["content"])  # the read_doc result
    assert "P-99881" in read["text"] and read["title"] == "Car Insurance"
    assert chat.sent_files == [("Car Insurance.pdf", b"bytes-of-drv-x", "application/pdf")]  # so the user can check


async def test_read_then_sent_doc_not_sent_twice(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Car Insurance", "x")
    _llm(monkeypatch, [[("read_doc", {"doc_id": d.id}), ("send_doc", {"doc_id": d.id})], "Here it is."])
    chat = FakeChat()
    await agent.run_agent(a, "q", chat)
    assert len(chat.sent_files) == 1


async def test_read_doc_scoped_to_user(users, fake_drive, monkeypatch):
    a, b = users
    theirs = await _doc(b, "Their Policy", "p", content="secret")
    fake = _llm(monkeypatch, [[("read_doc", {"doc_id": theirs.id})], "nothing"])
    chat = FakeChat()
    await agent.run_agent(a, "q", chat)
    assert json.loads(_tool_results(fake)[0]) == {"error": "not found"}
    assert chat.sent_files == []


async def test_bundles_save_send_replace(users, fake_drive, monkeypatch):
    a, b = users
    p = await _doc(a, "Passport", "p")
    s = await _doc(a, "Bank Statement", "s")
    theirs = await _doc(b, "Their Doc", "t")
    fake = _llm(monkeypatch, [[("save_bundle", {"name": "Visa", "doc_ids": [p.id, s.id, theirs.id]})], "Saved."])
    await agent.run_agent(a, "save these as visa", FakeChat())
    assert json.loads(fake.sent[-1]["messages"][-1]["content"]) == {"saved": "Visa", "titles": ["Passport", "Bank Statement"]}

    _llm(monkeypatch, [[("send_bundle", {"name": "visa"})], "Here's your Visa bundle."])
    chat = FakeChat()
    await agent.run_agent(a, "send my visa docs", chat)
    assert [f[0] for f in chat.sent_files] == ["Passport.pdf", "Bank Statement.pdf"]

    _llm(monkeypatch, [[("save_bundle", {"name": "VISA", "doc_ids": [p.id]})], "ok"])
    await agent.run_agent(a, "visa is just the passport now", FakeChat())
    fake = _llm(monkeypatch, [[("list_bundles", {}), ("send_bundle", {"name": "Taxes"})], "ok"])
    await agent.run_agent(a, "what bundles?", FakeChat())
    results = [json.loads(m["content"]) for m in fake.sent[-1]["messages"] if m["role"] == "tool"]
    assert results[0] == {"bundles": [{"name": "VISA", "titles": ["Passport"]}]}
    assert results[1] == {"error": "no bundle named Taxes", "bundles": ["VISA"]}


async def test_bundle_loses_deleted_docs_and_is_private(users, fake_drive, monkeypatch, db):
    a, b = users
    p = await _doc(a, "Passport", "p")
    await docs.save_bundle(a, "Visa", [p.id])
    await docs.delete_doc(a, p.id)
    assert await docs.get_bundle(a, "visa") == []
    assert await docs.get_bundle(b, "visa") is None


async def test_move_doc_updates_drive_and_database(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    fake = _llm(monkeypatch, [[("move_doc", {"doc_id": d.id, "location": "Identity/2026"})], "Moved."])
    assert await agent.run_agent(a, "move passport to Identity/2026", FakeChat()) == "Moved."
    moved = await docs.get_doc(a, d.id)
    assert moved.location == "Identity/2026"
    assert fake_drive["moved"] == [("drv-p", "Identity/2026")]


async def test_share_doc_creates_google_permission(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    _llm(monkeypatch, [[("share_doc", {"doc_id": d.id, "email": "friend@example.com", "role": "reader"})],
                       "Shared."])
    assert await agent.run_agent(a, "share passport with friend@example.com", FakeChat()) == "Shared."
    assert fake_drive["shared"] == [("drv-p", "friend@example.com", "reader")]


async def test_email_doc_downloads_and_sends_attachment(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    sent = []

    async def send_attachment(to_email, subject, name, data, mime):
        sent.append((to_email, subject, name, data, mime))

    monkeypatch.setattr(agent.outbound_email, "send_attachment", send_attachment)
    _llm(monkeypatch, [[("email_doc", {
        "doc_id": d.id,
        "to_email": "friend@example.com",
        "subject": "Your passport copy",
    })], "Emailed."])
    assert await agent.run_agent(a, "email passport to friend@example.com", FakeChat()) == "Emailed."
    assert sent == [("friend@example.com", "Your passport copy", "Passport.pdf",
                     b"bytes-of-drv-p", "application/pdf")]
