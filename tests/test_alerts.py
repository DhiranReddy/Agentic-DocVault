import asyncio
import dataclasses
import json
import logging

import respx

from app.integrations import alerts


@respx.mock
async def test_error_sent_to_admin_once_per_minute_without_token(monkeypatch):
    monkeypatch.setattr(alerts, "settings", dataclasses.replace(alerts.settings, admin_telegram_chat_id="777"))
    route = respx.post("https://api.telegram.org/botTT/sendMessage").respond(json={"ok": True})
    handler = alerts.AdminAlertHandler()
    log = logging.getLogger("test.alerts")
    log.addHandler(handler)
    log.propagate = False  # the app installs its own handler on the root logger
    try:
        try:
            raise RuntimeError("boom at https://api.telegram.org/botTT/getFile")
        except RuntimeError:
            log.exception("saving failed")
        log.error("second error, same minute")
        await asyncio.sleep(0.05)
    finally:
        log.removeHandler(handler)
    assert route.call_count == 1
    body = json.loads(route.calls[0].request.content)
    assert body["chat_id"] == "777"
    assert "saving failed" in body["text"] and "RuntimeError" in body["text"]
    assert "botTT" not in body["text"]


def test_warnings_ignored():
    assert alerts.AdminAlertHandler().level == logging.ERROR
