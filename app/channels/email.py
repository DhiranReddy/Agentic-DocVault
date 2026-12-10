"""Docs forwarded by email via Postmark inbound: <inbox>+<user code>@inbound.postmarkapp.com."""
import base64

from app.core.config import settings

SKIP_MIMES = {"application/pkcs7-signature", "application/x-pkcs7-signature", "text/calendar"}
MAX_ATTACHMENTS = 10


def address(code: str) -> str:
    local, domain = settings.postmark_inbound_address.split("@", 1)
    return f"{local}+{code}@{domain}"


def attachments(payload: dict) -> list[tuple[str, str, bytes]]:
    out = []
    for a in payload.get("Attachments") or []:
        if a.get("ContentID") or a.get("ContentType") in SKIP_MIMES:
            continue  # inline images are logos and signatures, not documents
        out.append((a.get("Name") or "attachment", a.get("ContentType") or "application/octet-stream",
                    base64.b64decode(a.get("Content") or "")))
    return out[:MAX_ATTACHMENTS]


class EmailChat:
    """Serves the email's attachments to the save pipeline; replies go to the user's own chat."""

    def __init__(self, reply_to, files: list[bytes]):
        self.reply_to, self.files = reply_to, files

    async def send_text(self, text: str) -> None:
        await self.reply_to.send_text(text)

    async def send_file(self, name: str, data: bytes, mime: str) -> None:
        await self.reply_to.send_file(name, data, mime)

    async def download(self, file_ref: str) -> bytes:
        return self.files[int(file_ref)]
