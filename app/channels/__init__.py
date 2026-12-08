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


class Chat(Protocol):
    async def send_text(self, text: str) -> None: ...
    async def send_file(self, name: str, data: bytes, mime: str) -> None: ...
    async def download(self, file_ref: str) -> bytes: ...
