import httpx

from app.channels import Incoming, chunks
from app.core.config import settings

# ponytail: pinned Graph API version; Meta retires versions about 2 years after release, bump it then
GRAPH = "https://graph.facebook.com/v23.0"


def parse(payload: dict) -> list[Incoming]:
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                base = dict(channel="whatsapp", external_id=m["from"], update_id=m["id"])
                kind = m.get("type")
                if kind == "text":
                    out.append(Incoming(**base, text=m["text"]["body"]))
                elif kind == "document":
                    d = m["document"]
                    out.append(Incoming(**base, file_ref=d["id"], file_name=d.get("filename"),
                                        mime=d.get("mime_type"), caption=d.get("caption")))
                elif kind == "image":
                    i = m["image"]
                    out.append(Incoming(**base, file_ref=i["id"], file_name="photo.jpg",
                                        mime=i.get("mime_type", "image/jpeg"), caption=i.get("caption")))
                elif kind != "reaction":
                    out.append(Incoming(**base))  # voice, video, sticker...: handle() explains
    return out


class WhatsAppChat:
    def __init__(self, external_id: str):
        self.to = external_id

    @property
    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {settings.whatsapp_token}"}

    async def _send(self, c: httpx.AsyncClient, payload: dict) -> None:
        r = await c.post(f"{GRAPH}/{settings.whatsapp_phone_number_id}/messages", headers=self._auth,
                         json={"messaging_product": "whatsapp", "to": self.to, **payload})
        r.raise_for_status()

    async def send_text(self, text: str) -> None:
        async with httpx.AsyncClient(timeout=30) as c:
            for part in chunks(text):
                await self._send(c, {"type": "text", "text": {"body": part}})

    async def send_file(self, name: str, data: bytes, mime: str) -> None:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{GRAPH}/{settings.whatsapp_phone_number_id}/media", headers=self._auth,
                             data={"messaging_product": "whatsapp", "type": mime},
                             files={"file": (name, data, mime)})
            r.raise_for_status()
            await self._send(c, {"type": "document", "document": {"id": r.json()["id"], "filename": name}})

    async def download(self, file_ref: str) -> bytes:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.get(f"{GRAPH}/{file_ref}", headers=self._auth)
            r.raise_for_status()
            r = await c.get(r.json()["url"], headers=self._auth)
            r.raise_for_status()
            return r.content

    async def send_template(self, text: str) -> None:
        """Outside the 24-hour window WhatsApp only delivers pre-approved templates. Ours has one body
        variable, e.g. "Reminder from DocVault: {{1}}", named in WHATSAPP_REMINDER_TEMPLATE."""
        async with httpx.AsyncClient(timeout=30) as c:
            await self._send(c, {"type": "template", "template": {
                "name": settings.whatsapp_reminder_template, "language": {"code": "en"},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": text}]}]}})
