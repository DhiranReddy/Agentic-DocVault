import hashlib
import hmac
import json

import httpx
import pytest
import respx

from app.services import docs
from app.integrations import drive, llm
from app import main
from app.channels import Incoming, whatsapp
from tests.fakes import FakeChat, FakeLLM

GRAPH = whatsapp.GRAPH


def _payload(*messages, statuses=None):
    value = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "PN"}}
    if messages:
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]}


def _sign(body: bytes, secret="wasecret"):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


@pytest.fixture
def handled(monkeypatch):
    calls = []

    async def fake(msg, chat):
        calls.append(msg)
    monkeypatch.setattr(main, "handle", fake)
    return calls


async def test_verify_challenge(client):
    ok = await client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "waverify",
                                                         "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = await client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                          "hub.challenge": "12345"})
    assert bad.status_code == 403


async def test_bad_signature_403(client, handled):
    body = json.dumps(_payload({"from": "9199", "id": "w1", "type": "text", "text": {"body": "hi"}})).encode()
    r = await client.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": _sign(body, "wrong")})
    assert r.status_code == 403
    assert handled == []


async def test_signed_payload_dispatched_once_per_message(db, client, handled):
    body = json.dumps(_payload({"from": "9199", "id": "w1", "type": "text", "text": {"body": "hi"}},
                               {"from": "9199", "id": "w2", "type": "text", "text": {"body": "bill"}})).encode()
    for _ in range(2):
        r = await client.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": _sign(body)})
        assert r.status_code == 200
    assert [m.update_id for m in handled] == ["w1", "w2"]


def test_parse_document_and_image():
    msgs = whatsapp.parse(_payload(
        {"from": "9199", "id": "w1", "type": "document",
         "document": {"id": "M1", "filename": "bill.pdf", "mime_type": "application/pdf", "caption": "dec"}},
        {"from": "9199", "id": "w2", "type": "image", "image": {"id": "M2", "mime_type": "image/jpeg"}},
        {"from": "9199", "id": "w3", "type": "text", "text": {"body": "electricity bill"}},
        {"from": "9199", "id": "w4", "type": "sticker", "sticker": {"id": "S"}},
        {"from": "9199", "id": "w5", "type": "reaction", "reaction": {"emoji": "👍"}}))
    assert msgs == [
        Incoming("whatsapp", "9199", "w1", file_ref="M1", file_name="bill.pdf", mime="application/pdf", caption="dec"),
        Incoming("whatsapp", "9199", "w2", file_ref="M2", file_name="photo.jpg", mime="image/jpeg"),
        Incoming("whatsapp", "9199", "w3", text="electricity bill"),
        Incoming("whatsapp", "9199", "w4"),  # unsupported: gets an explanation; reactions get nothing
    ]


def test_status_updates_ignored():
    assert whatsapp.parse(_payload(statuses=[{"id": "w1", "status": "delivered"}])) == []
    assert whatsapp.parse({"object": "whatsapp_business_account", "entry": []}) == []


@respx.mock
async def test_whatsapp_chat_send_and_download():
    msgs = respx.post(f"{GRAPH}/PN/messages").respond(json={"messages": [{"id": "x"}]})
    up = respx.post(f"{GRAPH}/PN/media").respond(json={"id": "MEDIA9"})
    respx.get(f"{GRAPH}/M1").respond(json={"url": "https://lookaside.fbsbx.com/m1", "mime_type": "application/pdf"})
    dl = respx.get("https://lookaside.fbsbx.com/m1").respond(content=b"PDF")
    chat = whatsapp.WhatsAppChat("9199")
    await chat.send_text("hi")
    await chat.send_file("Bill.pdf", b"PDF", "application/pdf")
    assert await chat.download("M1") == b"PDF"
    assert json.loads(msgs.calls[0].request.content) == {
        "messaging_product": "whatsapp", "to": "9199", "type": "text", "text": {"body": "hi"}}
    assert json.loads(msgs.calls[1].request.content) == {
        "messaging_product": "whatsapp", "to": "9199", "type": "document",
        "document": {"id": "MEDIA9", "filename": "Bill.pdf"}}
    assert b'filename="Bill.pdf"' in up.calls[0].request.content
    assert dl.calls[0].request.headers["authorization"] == "Bearer WT"


async def test_same_user_across_channels_sees_same_docs(db, monkeypatch):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1),"
                     "('whatsapp','9199',$1)", uid)
    d = await docs.insert_doc(uid, drive_file_id="drv-x", title="Electricity Bill", mime="application/pdf", size=1,
                              sha256="h", doc_type="bill", doc_date=None, issuer="", summary="", keywords="",
                              content_text="", source_channel="telegram")
    fake = FakeLLM([[("search_docs", {"query": "electricity"})], [("send_doc", {"doc_id": d.id})], "Here you go"])
    monkeypatch.setattr(llm, "client", lambda: fake)

    async def download(u, file_id):
        return b"PDF"
    monkeypatch.setattr(drive, "download", download)
    main._hits.clear()
    chat = FakeChat()
    await main.handle(Incoming("whatsapp", "9199", "w1", text="electricity bill"), chat)
    assert chat.sent_files == [("Electricity Bill.pdf", b"PDF", "application/pdf")]
    assert chat.texts == ["Here you go"]
