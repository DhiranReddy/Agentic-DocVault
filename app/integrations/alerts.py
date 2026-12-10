import asyncio
import logging
import time
import traceback

import httpx

from app.core.config import settings

THROTTLE_SECONDS = 60


class AdminAlertHandler(logging.Handler):
    """Sends ERROR logs to the admin's Telegram chat, at most one per minute."""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self._last = 0.0

    def emit(self, record: logging.LogRecord) -> None:
        if not settings.admin_telegram_chat_id or time.monotonic() - self._last < THROTTLE_SECONDS:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # not inside the app's event loop
        self._last = time.monotonic()
        text = f"DocVault error: {record.getMessage()}"
        if record.exc_info:
            text += "\n" + "".join(traceback.format_exception(*record.exc_info))[-2500:]
        if settings.telegram_bot_token:
            text = text.replace(settings.telegram_bot_token, "<bot-token>")
        loop.create_task(self._send(text[:3500]))

    async def _send(self, text: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
                             json={"chat_id": settings.admin_telegram_chat_id, "text": text})
        except Exception:
            pass  # never alert about alerting
