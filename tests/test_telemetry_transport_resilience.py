from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.device.infrastructure.kafka.device_event_consumer import KafkaEdgeEventConsumer, decode_event
from app.telemetry.domain.commands import RecordDeviceTelemetryCommand


def test_malformed_kafka_json_is_rejected_without_leaking_content(caplog):
    assert decode_event(b'private-secret-not-json') is None
    assert decode_event(b'\xff') is None
    assert decode_event(b'{"temperature":14}') == {"temperature": 14}
    assert "private-secret" not in caplog.text


@pytest.mark.asyncio
async def test_invalid_kafka_message_does_not_stop_following_messages(caplog):
    try:
        RecordDeviceTelemetryCommand(hardware_id="VINE-A001", payload={"humidity": "private-secret"})
    except ValidationError as error:
        invalid = error

    async def messages():
        for payload in (None, {"humidity": "private-secret"}, {"humidity": 70}):
            yield SimpleNamespace(value=payload, topic="telemetry", partition=0, offset=1)

    consumer = KafkaEdgeEventConsumer("", group_id="test-only")
    consumer._consumer = messages()
    consumer._dispatch = AsyncMock(side_effect=[invalid, None])
    await consumer._consume()
    assert consumer._dispatch.await_count == 2
    assert consumer._dispatch.call_args.args[1] == {"humidity": 70}
    assert "private-secret" not in caplog.text
    assert any(getattr(record, "event", None) == "kafka.message.rejected" for record in caplog.records)
