import asyncio
import dataclasses
import json
import logging

import respx
from types import SimpleNamespace

from app.integrations import alerts
from app.core.logging import event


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
            event(log, logging.ERROR, "saving_failed", exc_info=True)
        event(log, logging.ERROR, "second_error")
        await asyncio.sleep(0.05)
    finally:
        log.removeHandler(handler)
    assert route.call_count == 1
    body = json.loads(route.calls[0].request.content)
    assert body["chat_id"] == "777"
    assert "saving_failed" in body["text"] and "RuntimeError" in body["text"]
    assert "botTT" not in body["text"] and "boom at" not in body["text"]


def test_warnings_ignored():
    assert alerts.AdminAlertHandler().level == logging.ERROR


@respx.mock
async def test_alert_delivery_failure_is_logged_without_another_alert(monkeypatch):
    observed = []
    monkeypatch.setattr(alerts, "event", lambda *args, **kwargs: observed.append((args, kwargs)))
    respx.post("https://api.telegram.org/botTT/sendMessage").respond(status_code=500)
    await alerts.AdminAlertHandler()._send("safe event")
    assert observed[0][0][2] == "admin_alert_failed"
    assert observed[0][1]["alert"] is False


@respx.mock
async def test_first_error_sent_even_right_after_boot(monkeypatch):
    # time.monotonic() counts from boot on Linux; a fresh CI machine or server can read under 60 s
    monkeypatch.setattr(alerts, "settings", dataclasses.replace(alerts.settings, admin_telegram_chat_id="777"))
    monkeypatch.setattr(alerts, "time", SimpleNamespace(monotonic=lambda: 5.0))
    route = respx.post("https://api.telegram.org/botTT/sendMessage").respond(json={"ok": True})
    handler = alerts.AdminAlertHandler()
    log = logging.getLogger("test.alerts.boot")
    log.addHandler(handler)
    log.propagate = False
    try:
        event(log, logging.ERROR, "first_error")
        await asyncio.sleep(0.05)
    finally:
        log.removeHandler(handler)
    assert route.call_count == 1
