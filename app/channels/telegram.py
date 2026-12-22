import httpx

from app.channels import Incoming, chunks
from app.core.config import settings

API = "https://api.telegram.org"


def parse(update: dict) -> Incoming | None:
    msg = update.get("message")
    # private chats only: in a group, everyone in it could fetch the linked user's documents
    if not msg or msg.get("chat", {}).get("type") != "private":
        return None
    base = dict(channel="telegram", external_id=str(msg["chat"]["id"]), update_id=str(update["update_id"]),
                caption=msg.get("caption"))
    if d := msg.get("document"):
        return Incoming(**base, file_ref=d["file_id"], file_name=d.get("file_name"), mime=d.get("mime_type"),
                        file_size=d.get("file_size"))
    if photos := msg.get("photo"):
        p = max(photos, key=lambda p: (p.get("width", 0) * p.get("height", 0), p.get("file_size", 0)))
        return Incoming(**base, file_ref=p["file_id"], file_name="photo.jpg", mime="image/jpeg",
                        file_size=p.get("file_size"))
    if "text" in msg:
        return Incoming(**base, text=msg["text"])
    return Incoming(**base)  # voice, video, sticker...: handle() explains what it can take


class TelegramChat:
    def __init__(self, external_id: str):
        self.chat_id = external_id

    def _url(self, method: str) -> str:
        return f"{API}/bot{settings.telegram_bot_token}/{method}"

    async def send_text(self, text: str) -> None:
        async with httpx.AsyncClient(timeout=30) as c:
            for part in chunks(text):
                (await c.post(self._url("sendMessage"), json={"chat_id": self.chat_id, "text": part})).raise_for_status()

    async def send_file(self, name: str, data: bytes, mime: str) -> None:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(self._url("sendDocument"), data={"chat_id": self.chat_id},
                             files={"document": (name, data, mime)})
            r.raise_for_status()

    async def download(self, file_ref: str) -> bytes:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.get(self._url("getFile"), params={"file_id": file_ref})
            r.raise_for_status()
            path = r.json()["result"]["file_path"]
            r = await c.get(f"{API}/file/bot{settings.telegram_bot_token}/{path}")
            r.raise_for_status()
            return r.content
