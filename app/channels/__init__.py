from dataclasses import dataclass
from typing import Protocol


@dataclass
class Incoming:
    channel: str
    external_id: str
    update_id: str
    text: str | None = None
    file_ref: str | None = None
    file_name: str | None = None
    mime: str | None = None
    file_size: int | None = None
    caption: str | None = None


MAX_TEXT = 4096  # Telegram and WhatsApp both reject longer text messages


def chunks(text: str, size: int = MAX_TEXT) -> list[str]:
    """Split a long reply into sendable pieces, at a line break when there is one."""
    out = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        cut = cut if cut > 0 else size
        out.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return out + [text]


class Chat(Protocol):
    async def send_text(self, text: str) -> None: ...
    async def send_file(self, name: str, data: bytes, mime: str) -> None: ...
    async def download(self, file_ref: str) -> bytes: ...
