"""Shared, bounded DeepSeek transport; callers own their total operation deadline."""
import json
import logging
import time

import httpx
from anyio import CancelScope

from app.core.config import settings
from app.core.observability import log_event


logger = logging.getLogger(__name__)


class DeepSeekClient:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport
        self.client = None

    async def __aenter__(self):
        if not settings.DEEPSEEK_API_KEY:
            raise RuntimeError("DeepSeek is not configured")
        self.client = httpx.AsyncClient(
            base_url="https://api.deepseek.com",
            headers={"Authorization": "Bearer " + settings.DEEPSEEK_API_KEY},
            timeout=settings.DEEPSEEK_REQUEST_TIMEOUT_SECONDS,
            transport=self.transport or httpx.AsyncHTTPTransport(retries=0),
            follow_redirects=False,
        )
        await self.client.__aenter__()
        return self

    async def __aexit__(self, *args):
        with CancelScope(shield=True):
            return await self.client.__aexit__(*args)

    async def post_json(self, path: str, payload: dict) -> dict:
        started = time.monotonic()
        log_event(logger, logging.INFO, "deepseek.request.started")
        try:
            result = await self._post_json(path, payload)
        except (httpx.HTTPError, ValueError) as exc:
            log_event(logger, logging.WARNING, "deepseek.request.failed", error_type=type(exc).__name__,
                      status_code=exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None,
                      duration_ms=round((time.monotonic() - started) * 1000, 2))
            raise
        log_event(logger, logging.INFO, "deepseek.request.completed",
                  duration_ms=round((time.monotonic() - started) * 1000, 2))
        return result

    async def _post_json(self, path: str, payload: dict) -> dict:
        async with self.client.stream("POST", path, json=payload) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > 524288:
                    raise ValueError("DeepSeek response exceeds size limit")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object from DeepSeek")
            return data
