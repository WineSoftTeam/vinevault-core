"""Transport-independent physical validation; conservation thresholds are separate."""
from app.telemetry.domain.environment_policy import metric


def validate_environment_payload(payload: dict) -> dict:
    # Broad sensor envelope, not desired wine conservation limits. Null/missing is unknown.
    for name, low, high in (("temperature", -100, 150), ("humidity", 0, 100)):
        raw = payload.get(name)
        if raw is None:
            continue
        value = metric(raw)
        if value is None or not low <= value <= high:
            raise ValueError(f"Invalid {name} metric")
    return payload
