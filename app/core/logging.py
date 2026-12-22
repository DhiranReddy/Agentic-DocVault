import contextvars
import json
import logging
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id = contextvars.ContextVar("request_id", default=None)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_SAFE_ROUTE = re.compile(r"^/[A-Za-z0-9_{}./-]{0,150}$")
_FIELDS = {"channel", "method", "tool", "outcome", "reason", "route",
           "status_code", "duration_ms", "document_count", "count"}


def event(logger: logging.Logger, level: int, name: str, *, exc_info: bool = False,
          alert: bool = True, **fields: object) -> None:
    logger.log(level, name, extra={"event_name": name, "event_fields": fields, "skip_alert": not alert},
               exc_info=exc_info)


class SafeJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        name = getattr(record, "event_name", None)
        name = name if isinstance(name, str) and _SAFE_NAME.fullmatch(name) else "unstructured_log"
        component = record.name if _SAFE_NAME.fullmatch(record.name) else "unknown"
        data: dict[str, object] = {
            "level": record.levelname,
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "component": component,
            "event": name,
        }
        correlation = getattr(record, "request_id", None)
        if correlation:
            data["request_id"] = correlation
        fields = getattr(record, "event_fields", {})
        if isinstance(fields, dict):
            for key, value in fields.items():
                if key not in _FIELDS:
                    continue
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    data[key] = value
                elif isinstance(value, str) and (
                    (key == "route" and _SAFE_ROUTE.fullmatch(value))
                    or (key != "route" and _SAFE_NAME.fullmatch(value))
                ):
                    data[key] = value
        if record.exc_info:
            exc_type, _, tb = record.exc_info
            data["error_type"] = exc_type.__name__ if exc_type else "Exception"
            if tb:
                data["stack"] = [
                    {"function": frame.name, "line": frame.lineno}
                    for frame in traceback.extract_tb(tb)
                    if _SAFE_NAME.fullmatch(frame.name)
                ]
        return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


class RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


def configure_logging(level: str, alert_handler: logging.Handler) -> None:
    levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    level = level.upper()
    if level == "WARN":
        level = "WARNING"
    if level not in levels:
        raise ValueError("Invalid LOG_LEVEL; use DEBUG, INFO, WARNING, ERROR, or CRITICAL")
    formatter = SafeJsonFormatter()
    context_filter = RequestContextFilter()
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    console.addFilter(context_filter)
    alert_handler.setFormatter(formatter)
    alert_handler.addFilter(context_filter)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(alert_handler)
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "mcp", "httpx", "httpx2", "httpcore", "httpcore2"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    for name in ("httpx", "httpx2", "httpcore", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").disabled = True


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        correlation = uuid4().hex
        token = request_id.set(correlation)
        started = time.monotonic()
        status = None
        log = logging.getLogger("app.http")

        async def send_with_logging(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = correlation
            await send(message)

        def fields() -> dict[str, object]:
            method = scope.get("method", "")
            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
                method = "OTHER"
            return {"route": getattr(scope.get("route"), "path", "/_unmatched"), "method": method,
                    "status_code": status, "duration_ms": round((time.monotonic() - started) * 1000, 2)}

        try:
            await self.app(scope, receive, send_with_logging)
        except Exception:
            event(log, logging.ERROR, "http_request_failed", exc_info=True, **fields())
            raise
        else:
            event(log, logging.ERROR if status is not None and status >= 500 else logging.INFO,
                  "http_request_completed", **fields())
        finally:
            request_id.reset(token)
