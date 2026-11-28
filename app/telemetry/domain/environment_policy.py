"""Deterministic event/deadband sampling, independent of transports and SQL."""
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation


TEMPERATURE_DEADBAND = Decimal("0.5")
HUMIDITY_DEADBAND = Decimal("2.0")
HISTORY_HEARTBEAT = timedelta(hours=6)
THRESHOLD_KEYS = {
    "min_temp": "temperature_min", "max_temp": "temperature_max",
    "min_humidity": "humidity_min", "max_humidity": "humidity_max",
}


def naive_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def metric(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and abs(result) < Decimal("1000000") else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def configured_thresholds(configuration: dict) -> dict[str, Decimal | None]:
    result = {}
    for name, key in THRESHOLD_KEYS.items():
        try:
            raw = configuration.get(f"threshold.{key}")
            data = json.loads(raw) if isinstance(raw, str) else raw
            result[name] = metric(data.get("value")) if data and data.get("enabled", True) else None
        except (ValueError, TypeError, AttributeError):
            result[name] = None
    return result


def breaches(temperature, humidity, thresholds: dict) -> list[str]:
    values = {"min_temp": temperature, "max_temp": temperature,
              "min_humidity": humidity, "max_humidity": humidity}
    result = []
    for key, raw in thresholds.items():
        limit, value = metric(raw), metric(values.get(key))
        if limit is not None and value is not None:
            if (key.startswith("min_") and value < limit) or (key.startswith("max_") and value > limit):
                result.append(key)
    return sorted(result)


def bounds_status(temperature, humidity, thresholds: dict) -> bool | None:
    configured = {key: value for key, value in thresholds.items() if metric(value) is not None}
    if breaches(temperature, humidity, configured):
        return True
    if not configured or any(metric(temperature if "temp" in key else humidity) is None for key in configured):
        return None
    return False


def history_reason(*, temperature, humidity, timestamp: datetime, thresholds: dict, previous=None) -> str | None:
    if temperature is None and humidity is None:
        return None
    if previous is None:
        return "first_reading"
    if timestamp <= naive_utc(previous.occurred_at):
        return None  # Replayed/late events cannot move the baseline backwards.
    old_temperature = metric(previous.payload.get("temperature"))
    old_humidity = metric(previous.payload.get("humidity"))
    known = {key for key in thresholds if ("temp" in key and temperature is not None)
             or ("humidity" in key and humidity is not None)}
    old_thresholds = getattr(previous, "thresholds_snapshot", None) or thresholds
    if breaches(temperature, humidity, {k: v for k, v in thresholds.items() if k in known}) != breaches(
        old_temperature, old_humidity, {k: v for k, v in old_thresholds.items() if k in known}
    ):
        return "threshold_crossing"
    for current, old, delta in ((temperature, old_temperature, TEMPERATURE_DEADBAND),
                                (humidity, old_humidity, HUMIDITY_DEADBAND)):
        if current is not None and (old is None or abs(current - old) >= delta):
            return "deadband"
    if timestamp - naive_utc(previous.occurred_at) > HISTORY_HEARTBEAT:
        return "heartbeat"
    return None
