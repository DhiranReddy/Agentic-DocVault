import base64

import httpx

from app.core.config import settings

POSTMARK_SEND_URL = "https://api.postmarkapp.com/email"


class OutboundEmailError(Exception):
    pass


async def send_attachments(
    to_email: str, subject: str, body: str, attachments: list[tuple[str, bytes, str]],
) -> None:
    if not settings.postmark_server_token or not settings.postmark_from_email:
        raise OutboundEmailError("Outbound email is not configured")
    payload = {
        "From": settings.postmark_from_email,
        "To": to_email,
        "Subject": subject,
        "TextBody": body,
        "Attachments": [
            {"Name": name, "Content": base64.b64encode(data).decode(), "ContentType": mime}
            for name, data, mime in attachments
        ],
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            POSTMARK_SEND_URL,
            headers={"X-Postmark-Server-Token": settings.postmark_server_token, "Accept": "application/json"},
            json=payload,
        )
    if response.status_code not in (200, 201):
        raise OutboundEmailError(f"Postmark rejected the email: HTTP {response.status_code}")
    if response.json().get("ErrorCode", 0) != 0:
        raise OutboundEmailError("Postmark rejected the email")
