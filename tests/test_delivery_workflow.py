import hashlib
import hmac
import json

import httpx
import pytest

from app import main
from app.integrations import drive, llm
from app.services import docs, delivery, extract
from tests.fakes import FakeChat, FakeLLM


@pytest.mark.parametrize("channel", ["telegram", "whatsapp"])
async def test_webhook_draft_and_approval_sends_once(db, monkeypatch, channel):
    user_id = await db.fetchval("insert into users(google_sub) values('owner') returning id")
    external_id = "42" if channel == "telegram" else "9199"
    await db.execute("insert into chat_identities(channel, external_id, user_id) values($1,$2,$3)",
                     channel, external_id, user_id)
    doc = await docs.insert_doc(
        user_id, drive_file_id="file-1", title="Resume", mime="application/pdf", size=1, sha256="hash",
        doc_type="other", doc_date=None, issuer="", summary="", keywords="", content_text="",
        source_channel=channel)
    draft = {"method": "email", "recipient": "recruiter@example.com", "doc_ids": [doc.id],
             "subject": "Onboarding documents", "message": "Hello, please find my resume attached.",
             "role": "reader"}
    fake = FakeLLM([[("prepare_delivery", draft)]])
    monkeypatch.setattr(llm, "client", lambda: fake)
    chat = FakeChat()
    monkeypatch.setattr(main, "chat_for", lambda *_: chat)
    main._hits.clear()
    sent = []

    async def download(user, file_id):
        return b"resume bytes"

    async def send_email(*args):
        sent.append(args)

    monkeypatch.setattr(drive, "download", download)
    monkeypatch.setattr(delivery.outbound_email, "send_attachments", send_email)

    async def post(client, text, update_id):
        if channel == "telegram":
            payload = {"update_id": update_id, "message": {
                "message_id": update_id, "chat": {"id": 42, "type": "private"}, "text": text}}
            return await client.post("/webhooks/telegram", json=payload,
                                     headers={"X-Telegram-Bot-Api-Secret-Token": "whsec"})
        payload = {"entry": [{"changes": [{"value": {"messages": [{
            "from": external_id, "id": str(update_id), "type": "text", "text": {"body": text},
        }]}}]}]}
        body = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(b"wasecret", body, hashlib.sha256).hexdigest()
        return await client.post("/webhooks/whatsapp", content=body,
                                 headers={"X-Hub-Signature-256": signature})

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        assert (await post(client, "Email my resume to recruiter@example.com", 1)).status_code == 200
        assert not sent
        assert "recruiter@example.com" in chat.texts[0]
        assert "Resume.pdf" in chat.texts[0]
        assert "please find my resume" in chat.texts[0]
        assert (await post(client, "yes", 2)).status_code == 200
        assert (await post(client, "yes", 2)).status_code == 200

    assert sent == [("recruiter@example.com", "Onboarding documents",
                     "Hello, please find my resume attached.", [("Resume.pdf", b"resume bytes", "application/pdf")])]
    assert "Email sent" in chat.texts[-1]


async def test_upload_ai_filing_retrieve_and_approved_email(db, monkeypatch):
    user_id = await db.fetchval("insert into users(google_sub) values('owner') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1)", user_id)
    chat = FakeChat({"F": b"resume bytes"})
    monkeypatch.setattr(main, "chat_for", lambda *_: chat)
    main._hits.clear()

    async def describe(*args):
        return extract.DocMeta("Resume", "other", None, "", "Employment history", ""), "Resume details"

    async def choose(prompt):
        assert "job applications" in prompt
        return {"location": "Career/Applications"}

    async def upload(user, folder, name, data, mime):
        assert folder == "Career/Applications"
        return "drive-id", folder, "folder-id"

    async def download(user, file_id):
        return b"resume bytes"

    sent = []
    async def send_email(*args):
        sent.append(args)

    monkeypatch.setattr(extract, "describe", describe)
    monkeypatch.setattr(llm, "json_call", choose)
    monkeypatch.setattr(drive, "upload_to_location", upload)
    monkeypatch.setattr(drive, "download", download)
    monkeypatch.setattr(delivery.outbound_email, "send_attachments", send_email)

    async def post(client, update_id, **message):
        return await client.post("/webhooks/telegram", json={
            "update_id": update_id, "message": {"chat": {"id": 42, "type": "private"}, **message}},
            headers={"X-Telegram-Bot-Api-Secret-Token": "whsec"})

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
        assert (await post(client, 1, caption="Put it with my job applications",
                           document={"file_id": "F", "file_name": "resume.pdf",
                                     "mime_type": "application/pdf"})).status_code == 200
        doc_id = await db.fetchval("select id from documents where user_id=$1", user_id)
        assert doc_id and "Folder: DocVault/Career/Applications" in chat.texts[-1]
        draft = {"method": "email", "recipient": "recruiter@example.com", "doc_ids": [doc_id],
                 "subject": "Onboarding", "message": "Hello, please find my resume attached.", "role": "reader"}
        fake = FakeLLM([[("search_docs", {"query": "resume"})], [("prepare_delivery", draft)]])
        monkeypatch.setattr(llm, "client", lambda: fake)
        assert (await post(client, 2, text="Email my resume to recruiter@example.com for onboarding")).status_code == 200
        assert not sent
        assert "Hello, please find my resume attached." in chat.texts[-2]
        assert (await post(client, 3, text="yes")).status_code == 200

    assert sent == [("recruiter@example.com", "Onboarding", "Hello, please find my resume attached.",
                     [("Resume.pdf", b"resume bytes", "application/pdf")])]
