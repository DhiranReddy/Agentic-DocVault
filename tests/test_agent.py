import json

import pytest

from app.services import agent, docs
from app.integrations import drive, llm
from tests.fakes import FakeChat, FakeLLM


@pytest.fixture
async def users(db):
    a = await db.fetchval("insert into users(google_sub) values('a') returning id")
    b = await db.fetchval("insert into users(google_sub) values('b') returning id")
    return a, b


async def _pending(u):
    from app.database import pool
    return await pool().fetchval("select doc_id from pending_deletes where user_id=$1", u)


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

    async def share_file(u, file_id, email, role, message):
        state["shared"].append((file_id, email, role, message))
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
    assert fake_drive["renamed"] == [] and not await _pending(a)


async def test_concurrent_agent_sessions_keep_users_and_chats_separate(users, fake_drive, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    a, b = users
    first = await _doc(a, "Passport", "p")
    second = await _doc(b, "Resume", "r")

    class ConcurrentLLM:
        def __init__(self):
            self.chat = self.completions = self

        async def create(self, **kwargs):
            await asyncio.sleep(0)
            messages = kwargs["messages"]
            if messages[-1]["role"] == "user":
                doc_id = first.id if messages[-1]["content"] == "passport" else second.id
                call = SimpleNamespace(id="call", function=SimpleNamespace(
                    name="read_doc", arguments=json.dumps({"doc_id": doc_id})))
                message = SimpleNamespace(content=None, tool_calls=[call])
            else:
                message = SimpleNamespace(content="Done", tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    fake = ConcurrentLLM()
    monkeypatch.setattr(llm, "client", lambda: fake)
    first_chat, second_chat = FakeChat(), FakeChat()
    await asyncio.gather(
        agent.run_agent(a, "passport", first_chat, channel="telegram", external_id="1"),
        agent.run_agent(b, "resume", second_chat, channel="whatsapp", external_id="2"),
    )
    assert first_chat.sent_files == [("Passport.pdf", b"bytes-of-drv-p", "application/pdf")]
    assert second_chat.sent_files == [("Resume.pdf", b"bytes-of-drv-r", "application/pdf")]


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
    assert not await _pending(a)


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
        "save_bundle", "send_bundle", "list_bundles", "move_doc", "prepare_delivery"}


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


async def test_no_cancels_a_pending_delete(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    _llm(monkeypatch, [[("delete_doc", {"doc_id": d.id})]])
    await agent.run_agent(a, "delete it", FakeChat())
    assert await agent.run_agent(a, "no", FakeChat()) == "Okay, nothing was deleted."
    assert await docs.get_doc(a, d.id)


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


async def test_share_doc_requires_approval(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [d.id], "method": "drive", "recipient": "friend@example.com",
        "role": "reader", "subject": "", "message": "Here is my passport."})]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    assert await agent.run_agent(a, "share passport with friend@example.com", chat, **scope) == \
        "Please review the draft above."
    assert "friend@example.com" in chat.texts[0] and "Passport.pdf" in chat.texts[0]
    assert fake_drive["shared"] == []
    assert await agent.run_agent(a, "yes", chat, **scope) == \
        "Shared 1 document(s) with friend@example.com via Google Drive."
    assert fake_drive["shared"] == [("drv-p", "friend@example.com", "reader", "Here is my passport.")]
    await agent.run_agent(a, "yes", chat, **scope)
    assert len(fake_drive["shared"]) == 1


async def test_email_docs_require_approval(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    second = await _doc(a, "Resume", "r")
    sent = []

    async def send_attachments(to_email, subject, body, attachments):
        sent.append((to_email, subject, body, attachments))

    from app.services import delivery
    monkeypatch.setattr(delivery.outbound_email, "send_attachments", send_attachments)
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [d.id, second.id], "method": "email",
        "recipient": "friend@example.com", "role": "reader",
        "subject": "Your passport copy",
        "message": "Hello, please find my documents attached.",
    })]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    assert await agent.run_agent(a, "email my documents to friend@example.com", chat, **scope) == \
        "Please review the draft above."
    assert "Resume.pdf" in chat.texts[0] and "Hello, please find" in chat.texts[0]
    assert not sent
    assert await agent.run_agent(a, "yes", chat, **scope) == \
        "Email sent to friend@example.com with 2 document(s)."
    assert sent == [("friend@example.com", "Your passport copy", "Hello, please find my documents attached.", [
        ("Passport.pdf", b"bytes-of-drv-p", "application/pdf"),
        ("Resume.pdf", b"bytes-of-drv-r", "application/pdf")])]


async def test_draft_is_chat_scoped_and_can_be_cancelled(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [d.id], "method": "drive", "recipient": "friend@example.com",
        "role": "reader", "subject": "", "message": "Here is my document."})]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    await agent.run_agent(a, "share passport", chat, **scope)
    assert await agent.run_agent(a, "yes", chat, channel="whatsapp", external_id="42") == \
        "There is no pending delivery in this chat."
    assert not fake_drive["shared"]
    assert "cancelled" in await agent.run_agent(a, "no", chat, **scope)
    assert "no pending" in (await agent.run_agent(a, "yes", chat, **scope)).lower()
    assert not fake_drive["shared"]


async def test_expired_or_changed_draft_never_delivers(users, fake_drive, monkeypatch, db):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    args = {"doc_ids": [d.id], "method": "drive", "recipient": "friend@example.com",
            "role": "reader", "subject": "", "message": "Here is my document."}
    _llm(monkeypatch, [[("prepare_delivery", args)], [("prepare_delivery", args)]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    await agent.run_agent(a, "share passport", chat, **scope)
    await db.execute("update delivery_drafts set expires_at=now() - interval '1 second'")
    assert "expired" in await agent.run_agent(a, "yes", chat, **scope)
    await agent.run_agent(a, "share passport", chat, **scope)
    await docs.rename_doc(a, d.id, "Changed")
    assert "Nothing was sent" in await agent.run_agent(a, "yes", chat, **scope)
    assert not fake_drive["shared"]


async def test_other_users_documents_and_legacy_tools_cannot_bypass_preview(users, fake_drive, monkeypatch):
    a, b = users
    d = await _doc(b, "Passport", "p")
    args = {"doc_ids": [d.id], "method": "drive", "recipient": "friend@example.com",
            "role": "reader", "subject": "", "message": "Here is my document."}
    _llm(monkeypatch, [[("prepare_delivery", args)]])
    chat = FakeChat()
    reply = await agent.run_agent(a, "share passport", chat, channel="telegram", external_id="42")
    assert "not found" in reply
    result = await agent._run_tool(a, chat, "share_doc",
                                   json.dumps({"doc_id": d.id, "email": "friend@example.com"}),
                                   {"sent": set(), "read": set()}, "telegram", "42")
    assert "unknown tool" in result["error"]
    assert not chat.texts and not fake_drive["shared"]


async def test_concurrent_approval_delivers_at_most_once(users, fake_drive, monkeypatch):
    import asyncio

    a, _ = users
    d = await _doc(a, "Passport", "p")
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [d.id], "method": "drive", "recipient": "friend@example.com",
        "role": "reader", "subject": "", "message": "Here is my document."})]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    await agent.run_agent(a, "share passport", chat, **scope)
    await asyncio.gather(agent.run_agent(a, "yes", chat, **scope), agent.run_agent(a, "yes", chat, **scope))
    assert len(fake_drive["shared"]) == 1


async def test_failed_preview_cannot_be_approved(users, fake_drive, monkeypatch):
    a, _ = users
    d = await _doc(a, "Passport", "p")
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [d.id], "method": "drive", "recipient": "friend@example.com",
        "role": "reader", "subject": "", "message": "Here is my document."})]])

    class BrokenChat(FakeChat):
        async def send_text(self, text):
            raise RuntimeError("chat unavailable")

    scope = {"channel": "telegram", "external_id": "42"}
    with pytest.raises(RuntimeError, match="MCP tool prepare_delivery failed"):
        await agent.run_agent(a, "share passport", BrokenChat(), **scope)
    assert "no pending" in (await agent.run_agent(a, "yes", FakeChat(), **scope)).lower()
    assert not fake_drive["shared"]


async def test_partial_drive_failure_reports_what_was_shared(users, fake_drive, monkeypatch):
    a, _ = users
    first = await _doc(a, "Passport", "p")
    second = await _doc(a, "Resume", "r")
    third = await _doc(a, "Photo", "f")
    calls = []

    async def share(user_id, file_id, recipient, role, message):
        calls.append(file_id)
        if file_id == "drv-r":
            raise RuntimeError("provider unavailable")
        return "link"

    monkeypatch.setattr(drive, "share_file", share)
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [first.id, second.id, third.id], "method": "drive", "recipient": "hr@example.com",
        "role": "reader", "subject": "", "message": "Onboarding documents."})]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    await agent.run_agent(a, "share my onboarding documents", chat, **scope)
    result = await agent.run_agent(a, "yes", chat, **scope)
    assert "Confirmed shared: Passport" in result
    assert "Resume could not be confirmed" in result
    assert "remaining documents were not attempted" in result
    assert calls == ["drv-p", "drv-r"]


async def test_email_failure_is_not_reported_as_success_or_automatically_retried(users, fake_drive, monkeypatch):
    from app.services import delivery

    a, _ = users
    doc = await _doc(a, "Passport", "p")
    calls = []

    async def fail(*args):
        calls.append(args)
        raise RuntimeError("provider timed out")

    monkeypatch.setattr(delivery.outbound_email, "send_attachments", fail)
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [doc.id], "method": "email", "recipient": "hr@example.com",
        "role": "reader", "subject": "Onboarding", "message": "Please see the attachment."})]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    await agent.run_agent(a, "email my passport", chat, **scope)
    result = await agent.run_agent(a, "yes", chat, **scope)
    assert "could not be confirmed" in result
    assert "before creating another draft" in result
    await agent.run_agent(a, "yes", chat, **scope)
    assert len(calls) == 1


async def test_oversized_email_is_not_sent(users, fake_drive, monkeypatch):
    from app.services import delivery

    a, _ = users
    doc = await _doc(a, "Passport", "p")
    sent = []

    async def send(*args):
        sent.append(args)

    monkeypatch.setattr(delivery, "MAX_ATTACHMENT_BYTES", 1)
    monkeypatch.setattr(delivery.outbound_email, "send_attachments", send)
    _llm(monkeypatch, [[("prepare_delivery", {
        "doc_ids": [doc.id], "method": "email", "recipient": "hr@example.com",
        "role": "reader", "subject": "Onboarding", "message": "Please see the attachment."})]])
    chat = FakeChat()
    scope = {"channel": "telegram", "external_id": "42"}
    await agent.run_agent(a, "email my passport", chat, **scope)
    assert "Nothing was sent" in await agent.run_agent(a, "yes", chat, **scope)
    assert not sent


async def test_pending_delete_is_stored_so_any_server_can_confirm_it(users, fake_drive, monkeypatch, db):
    a, _ = users
    d = await _doc(a, "Electricity Bill", "x")
    _llm(monkeypatch, [[("delete_doc", {"doc_id": d.id})]])
    await agent.run_agent(a, "delete it", FakeChat())
    assert await _pending(a) == d.id
    await db.execute("update pending_deletes set expires_at = now() - interval '1 second'")
    _llm(monkeypatch, ["Okay."])
    await agent.run_agent(a, "yes", FakeChat())
    assert await docs.get_doc(a, d.id) is not None and not await _pending(a)


async def test_llm_extra_body_sent_on_every_call(users, fake_drive, monkeypatch):
    # e.g. NVIDIA's switch that stops "thinking" models from spending seconds before each answer
    import dataclasses
    from app.integrations import llm as llm_module
    a, _ = users
    body = '{"chat_template_kwargs": {"enable_thinking": false}}'
    monkeypatch.setattr(llm_module, "settings", dataclasses.replace(llm_module.settings, llm_extra_body=body))
    fake = _llm(monkeypatch, [[("list_recent", {})], "Nothing yet.", '{"ok": 1}'])
    await agent.run_agent(a, "what do I have", FakeChat())
    await llm_module.json_call("say ok")
    assert [r.get("extra_body") for r in fake.sent] == [json.loads(body)] * 3
