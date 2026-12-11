import asyncio
import io
import json
import logging

import httpx
from fastapi import BackgroundTasks

from app.core.logging import RequestContextFilter, SafeJsonFormatter, event
from app.core.security_headers import SecureFastAPI


def test_json_formatter_uses_level_then_utc_timestamp_and_hides_untrusted_content():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(SafeJsonFormatter())
    logger = logging.getLogger("test.safe_logging")
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        try:
            raise RuntimeError("secret token and private document")
        except RuntimeError:
            event(logger, logging.ERROR, "document_save_failed", exc_info=True,
                  channel="telegram", filename="private.pdf")
        logger.error("third party leaked a secret: %s", "token")
    finally:
        logger.removeHandler(handler)
    first, second = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert list(first)[:2] == ["level", "timestamp"]
    assert first["level"] == "ERROR" and first["timestamp"].endswith("Z")
    assert first["event"] == "document_save_failed" and first["error_type"] == "RuntimeError"
    assert first["stack"] and first["channel"] == "telegram"
    assert second["event"] == "unstructured_log"
    assert "secret" not in stream.getvalue() and "private" not in stream.getvalue()


async def test_request_ids_isolate_concurrent_background_events_and_hide_query():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(SafeJsonFormatter())
    handler.addFilter(RequestContextFilter())
    logger = logging.getLogger("test.background")
    http_logger = logging.getLogger("app.http")
    logger.addHandler(handler)
    http_logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    test_app = SecureFastAPI()

    async def background():
        await asyncio.sleep(0)
        event(logger, logging.INFO, "background_finished")

    @test_app.get("/work")
    async def work(tasks: BackgroundTasks):
        tasks.add_task(background)
        return {"ok": True}

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=test_app), base_url="https://test") as client:
            first, second = await asyncio.gather(client.get("/work?token=secret"), client.get("/work?name=private"))
    finally:
        logger.removeHandler(handler)
        http_logger.removeHandler(handler)
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = {first.headers["x-request-id"], second.headers["x-request-id"]}
    assert len(ids) == 2
    assert {r["request_id"] for r in records if r["event"] == "http_request_completed"} == ids
    assert {r["request_id"] for r in records if r["event"] == "background_finished"} == ids
    assert all(r.get("route") == "/work" for r in records if r["event"] == "http_request_completed")
    assert "secret" not in stream.getvalue() and "private" not in stream.getvalue()


async def test_unhandled_error_is_logged_without_exception_message():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(SafeJsonFormatter())
    handler.addFilter(RequestContextFilter())
    logger = logging.getLogger("app.http")
    logger.addHandler(handler)
    test_app = SecureFastAPI()

    @test_app.get("/error")
    async def fail():
        raise ValueError("private document or token")

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=test_app, raise_app_exceptions=False), base_url="http://test"
        ) as client:
            response = await client.get("/error?code=secret")
    finally:
        logger.removeHandler(handler)
    record = json.loads(stream.getvalue())
    assert response.status_code == record["status_code"] == 500
    assert record["event"] == "http_request_failed" and record["error_type"] == "ValueError"
    assert record["request_id"] == response.headers["x-request-id"]
    assert "private" not in stream.getvalue() and "secret" not in stream.getvalue()
