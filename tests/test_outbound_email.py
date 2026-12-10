import json

import httpx
import respx
from types import SimpleNamespace

from app.integrations import outbound_email
from app.core.config import settings


@respx.mock
async def test_send_attachment_posts_postmark(monkeypatch):
    monkeypatch.setattr(outbound_email, "settings",
                        SimpleNamespace(postmark_server_token="server-token",
                                        postmark_from_email="sender@example.com"))
    route = respx.post(outbound_email.POSTMARK_SEND_URL).respond(json={"Message": "OK"}, status_code=200)

    await outbound_email.send_attachment(
        "friend@example.com", "Passport", "Passport.pdf", b"%PDF", "application/pdf")

    assert route.calls[0].request.headers["x-postmark-server-token"] == "server-token"
    body = json.loads(route.calls[0].request.content)
    assert body["To"] == "friend@example.com"
    assert body["From"] == "sender@example.com"
    assert body["Attachments"][0]["Name"] == "Passport.pdf"
