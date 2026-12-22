import json

import pytest
import respx
from types import SimpleNamespace

from app.integrations import outbound_email


@respx.mock
async def test_send_attachment_posts_postmark(monkeypatch):
    monkeypatch.setattr(outbound_email, "settings",
                        SimpleNamespace(postmark_server_token="server-token",
                                        postmark_from_email="sender@example.com"))
    route = respx.post(outbound_email.POSTMARK_SEND_URL).respond(json={"Message": "OK"}, status_code=200)

    await outbound_email.send_attachments(
        "friend@example.com", "Passport", "Here are the documents.",
        [("Passport.pdf", b"%PDF", "application/pdf"), ("Photo.png", b"png", "image/png")])

    assert route.calls[0].request.headers["x-postmark-server-token"] == "server-token"
    body = json.loads(route.calls[0].request.content)
    assert body["To"] == "friend@example.com"
    assert body["From"] == "sender@example.com"
    assert body["Attachments"][0]["Name"] == "Passport.pdf"
    assert body["Attachments"][1]["Name"] == "Photo.png"
    assert body["TextBody"] == "Here are the documents."


@respx.mock
async def test_send_attachments_surfaces_provider_rejection(monkeypatch):
    monkeypatch.setattr(outbound_email, "settings",
                        SimpleNamespace(postmark_server_token="server-token",
                                        postmark_from_email="sender@example.com"))
    respx.post(outbound_email.POSTMARK_SEND_URL).respond(status_code=422, json={"ErrorCode": 300})
    with pytest.raises(outbound_email.OutboundEmailError, match="HTTP 422"):
        await outbound_email.send_attachments(
            "friend@example.com", "Passport", "Here it is.", [("Passport.pdf", b"%PDF", "application/pdf")])
