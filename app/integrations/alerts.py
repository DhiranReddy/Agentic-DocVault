import asyncio
import logging
import time
import httpx

from app.core.config import settings
from app.core.logging import SafeJsonFormatter, event

THROTTLE_SECONDS = 60
log = logging.getLogger(__name__)


class AdminAlertHandler(logging.Handler):
    """Sends ERROR logs to the admin's Telegram chat, at most one per minute."""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self._last = float("-inf")  # monotonic() can be under 60 s right after boot
        self.setFormatter(SafeJsonFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        if (getattr(record, "skip_alert", False) or not settings.admin_telegram_chat_id
                or time.monotonic() - self._last < THROTTLE_SECONDS):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # not inside the app's event loop
        self._last = time.monotonic()
        text = f"DocVault error: {self.format(record)}"
        loop.create_task(self._send(text[:3500]))

    async def _send(self, text: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                response = await c.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
                                        json={"chat_id": settings.admin_telegram_chat_id, "text": text})
                response.raise_for_status()
        except httpx.HTTPError:
            event(log, logging.ERROR, "admin_alert_failed", exc_info=True, alert=False)
