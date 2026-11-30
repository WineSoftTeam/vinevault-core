from fastapi import APIRouter, Depends, HTTPException, status
import logging
from app.core.observability import log_event

from app.dependencies import get_current_edge_device, get_telemetry_command_service
from app.device.domain.models import EdgeDevice
from app.telemetry.applications.command_handlers import TelemetryCommandServiceImpl
from app.telemetry.domain.commands import RecordDeviceTelemetryCommand
from ..resources import RecordDeviceTelemetryRequest, TelemetryRecordResponse


router = APIRouter(prefix="/api/v1/edges", tags=["Telemetry"])
logger = logging.getLogger(__name__)


@router.post("/devices/telemetry", status_code=status.HTTP_201_CREATED)
async def record_device_telemetry(
    request: RecordDeviceTelemetryRequest,
    edge_device: EdgeDevice = Depends(get_current_edge_device),
    service: TelemetryCommandServiceImpl = Depends(get_telemetry_command_service),
) -> TelemetryRecordResponse:
    try:
        command = RecordDeviceTelemetryCommand(
            device_id=request.device_id,
            hardware_id=request.hardware_id,
            payload=request.payload,
            occurred_at=request.occurred_at,
            source=request.source,
        )
        record = await service.handle_record_device_telemetry(command)
        return TelemetryRecordResponse.from_domain(record)
    except ValueError as e:
        detail = str(e)
        log_event(logger, logging.WARNING, "telemetry.ingestion.rejected",
                  reason="device_not_found" if detail == "Device not found" else "invalid_telemetry")
        if detail == "Device not found":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid telemetry request")
