"""JSON operational logs. Never log bodies, headers, SQL parameters or exception text."""
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import math
import re
import time
from uuid import UUID, uuid4

from starlette.datastructures import MutableHeaders


request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)
logger = logging.getLogger(__name__)
_KEY_VALUE = re.compile(
    r'''(?i)(["']?(?:authorization|api[_-]?key|password|passwd|token|access_token|refresh_token|secret|secret_key)["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}]+)'''
)


def redact(value: str) -> str:
    # Defense in depth for legacy/third-party messages. New events contain no user data.
    from app.core.config import settings

    value = re.sub(r"(?i)\b(?:postgres(?:ql)?(?:\+asyncpg)?|https?)://[^\s]+", "[URL REDACTED]", value)
    for name in ("SECRET_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "DATABASE_PASSWORD",
                 "DATABASE_URL", "EDGE_DEVICE_1_API_KEY", "EDGE_DEVICE_2_API_KEY"):
        secret = getattr(settings, name, "")
        if secret:
            value = value.replace(secret, "[REDACTED]")
    value = re.sub(r"(?i)\bBearer\s+[^\s\"',;]+", "Bearer [REDACTED]", value)
    value = re.sub(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b", "[TOKEN REDACTED]", value)
    return _KEY_VALUE.sub(r"\1[REDACTED]", value)


class SafeJSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        try:
            message = redact(record.getMessage()) if not record.exc_info else "operation.failed"
        except (TypeError, ValueError):
            message = "log.format_failed"
        data = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "service": "vinevault-core",
            "module": record.name,
            "message": message,
            "request_id": getattr(record, "request_id", None) or request_id_context.get(),
        }
        if record.exc_info and record.exc_info[0]:
            data["error_type"] = record.exc_info[0].__name__
        # Explicit allowlist: arbitrary extras may include credentials/payloads.
        for key in ("event", "error_type", "reason", "route", "method", "status_code", "duration_ms", "history_saved"):
            value = getattr(record, key, None)
            if value is not None:
                if isinstance(value, str):
                    data[key] = redact(value)
                elif isinstance(value, (int, bool)) or (isinstance(value, float) and math.isfinite(value)):
                    data[key] = value
        return json.dumps(data, ensure_ascii=False, allow_nan=False)


def configure_logging() -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    for handler in root.handlers:
        handler.setFormatter(SafeJSONFormatter())
    # Uvicorn's default handlers otherwise duplicate logs and append raw tracebacks.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        target.handlers.clear()
        target.propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # Own access event omits query strings.
    for name in ("httpx", "httpcore", "aiokafka"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.CRITICAL)
    logging.getLogger("sqlalchemy.pool").setLevel(logging.CRITICAL)


def log_event(log, level: int, event: str, **fields) -> None:
    fields.setdefault("request_id", request_id_context.get())
    log.log(level, event, extra={"event": event, **fields})


class RequestCorrelationMiddleware:
    """Pure ASGI: works with streaming; does not consume or buffer request bodies."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        supplied = dict(scope.get("headers", [])).get(b"x-request-id", b"")
        try:
            correlation = str(UUID(supplied.decode("ascii")))
        except (ValueError, UnicodeError):
            correlation = str(uuid4())
        scope.setdefault("state", {})["request_id"] = correlation
        token = request_id_context.set(correlation)
        started = time.monotonic()
        status = 500
        failed = False

        async def correlated_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = correlation
            await send(message)

        try:
            await self.app(scope, receive, correlated_send)
        except Exception:
            failed = True
            raise
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            log_event(logger, logging.ERROR if failed else logging.INFO,
                      "http.request.failed" if failed else "http.request.completed", route=route,
                      request_id=correlation,
                      method=scope["method"], status_code=status,
                      duration_ms=round((time.monotonic() - started) * 1000, 2))
            request_id_context.reset(token)
