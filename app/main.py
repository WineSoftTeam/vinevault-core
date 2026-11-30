import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from .core.space_security import authorize_inventory_autocomplete, authorize_space_request
from fastapi.middleware.cors import CORSMiddleware

from .core.config import settings
from .core.observability import configure_logging, log_event, RequestCorrelationMiddleware
from .core.database import AsyncSessionLocal, close_db, init_db
from .device.domain.models import EdgeDevice
from .device.domain.models.value_objects import ApiKey
from .device.infrastructure.database.repositories import (
    DeviceAssignmentRepository,
    EdgeDeviceRepository,
)
from .device.infrastructure.seeds.factory_inventory import reconcile_factory_devices
from .device.infrastructure.database import models as _device_models  # noqa: F401
from .device.infrastructure.kafka import KafkaDeviceEventPublisher
from .device.infrastructure.kafka.device_event_consumer import KafkaEdgeEventConsumer
from .shared.infrastructure.database import models as _shared_models  # noqa: F401
from .subscriptions.infrastructure.database import models as _subscription_models  # noqa: F401
from .shared.infrastructure.kafka import KafkaOutboxPublisher
from .device.interfaces.rest.controllers.device_controller import router as device_router
from .device.interfaces.rest.controllers.alert_controller import router as alert_router
from .device.interfaces.rest.controllers.edge_controller import router as edge_router
from .device.interfaces.rest.controllers.organization_controller import router as organization_router
from .device.interfaces.rest.controllers.space_controller import router as space_router
from .device.interfaces.rest.controllers.user_context_controller import router as user_context_router
from .device.interfaces.rest.controllers.threshold_controller import router as threshold_router
from .iam import router as iam_router
from .telemetry.infrastructure.database import models as _telemetry_models  # noqa: F401
from .telemetry.interfaces.rest.controllers.telemetry_controller import router as telemetry_router
from .shared.exceptions import setup_exception_handlers
from .wine_cellar.interfaces.rest.controllers.wine_cellar_controller import router as wine_cellar_router
from .wine_cellar.interfaces.rest.controllers.inventory_export_controller import router as inventory_export_router
from .inventory_intelligence.interfaces.rest.controllers.intelligence_controller import router as intelligence_router
from .inventory_intelligence.interfaces.rest.controllers.wine_autocomplete_controller import router as autocomplete_router
from .assistant.interfaces.rest.controllers.assistant_controller import router as assistant_router
from .subscriptions.interfaces.rest.controllers.subscription_controller import router as subscription_router
from .profile.interfaces.rest.controllers.profile_controller import router as profile_router
from .analytics.interfaces.rest.controller import router as analytics_router

configure_logging()
logger = logging.getLogger(__name__)

async def seed_fixed_factory_devices(
    device_event_publisher: KafkaDeviceEventPublisher | None = None,
) -> None:
    """Compatibility entry point; both old seed paths now reconcile all 50 devices."""
    await seed_factory_devices(device_event_publisher)


async def seed_factory_devices(
    device_event_publisher: KafkaDeviceEventPublisher | None = None,
) -> None:
    """Complete and normalize SN-0001..SN-0050 in one transaction."""
    async with AsyncSessionLocal() as session:
        changes = await reconcile_factory_devices(session)
        if device_event_publisher is not None and changes:
            assignments = {assignment.device.id: assignment for assignment in
                           await DeviceAssignmentRepository(session).find_all_by_device_ids(
                               [device.id for device, _ in changes])}
            for device, change_type in changes:
                assignment = assignments.get(device.id)
                if assignment is not None:
                    # Do not report paired devices as unassigned/offline on normalization.
                    assignment.device = device
                    await device_event_publisher.publish_assignment_changed(assignment, change_type=change_type)
                else:
                    await device_event_publisher.publish_device_changed(device, change_type=change_type)
        logger.info("Factory inventory reconciled: %s created, %s updated",
                    sum(kind == "CREATED" for _, kind in changes),
                    sum(kind == "UPDATED" for _, kind in changes))


async def seed_edge_devices() -> None:
    """Seed two deterministic edge credentials for development and tests."""
    edge_device_seeds = settings.EDGE_DEVICE_SEEDS
    if not edge_device_seeds:
        logger.info("No edge device seed credentials configured; skipping edge seed")
        return

    async with AsyncSessionLocal() as session:
        edge_repo = EdgeDeviceRepository(session)
        desired_names = {seed["name"] for seed in edge_device_seeds}
        existing_edge_devices = await edge_repo.find_all()

        for existing in existing_edge_devices:
            if existing.name not in desired_names:
                await edge_repo.delete(existing)

        for seed in edge_device_seeds:
            existing = await edge_repo.find_by_name(seed["name"])
            if existing is None:
                await edge_repo.save(
                    EdgeDevice(
                        name=seed["name"],
                        api_key=ApiKey(value=seed["api_key"]),
                        active=True,
                    )
                )
                logger.info("Seeded edge device %s", seed["name"])
                continue

            needs_update = existing.api_key.value != seed["api_key"] or not existing.active
            if needs_update:
                existing.rotate_api_key(ApiKey(value=seed["api_key"]))
                existing.active = True
                await edge_repo.save(existing)
                logger.info("Updated edge device %s", seed["name"])
            else:
                logger.info("Edge device %s already present, skipping seed", seed["name"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle startup and shutdown events."""
    logger.info("Starting up %s...", settings.SERVICE_NAME)

    device_event_publisher = KafkaDeviceEventPublisher(settings.KAFKA_BOOTSTRAP_SERVERS)
    device_event_consumer = KafkaEdgeEventConsumer(
        settings.KAFKA_BOOTSTRAP_SERVERS,
        group_id=settings.KAFKA_CONSUMER_GROUP_ID,
        device_event_publisher=device_event_publisher,
    )
    outbox_publisher = KafkaOutboxPublisher(device_event_publisher=device_event_publisher)
    await device_event_publisher.start()
    app.state.device_event_publisher = device_event_publisher
    app.state.device_event_consumer = device_event_consumer
    app.state.outbox_publisher = outbox_publisher

    try:
        await init_db()
        logger.info("Database initialized")

        await seed_factory_devices(device_event_publisher)
        await seed_edge_devices()
        await outbox_publisher.start()
        await device_event_consumer.start()

        yield
    finally:
        logger.info("Shutting down %s...", settings.SERVICE_NAME)
        await device_event_consumer.stop()
        await outbox_publisher.stop()
        await device_event_publisher.stop()
        await close_db()
        logger.info("Shutdown complete")


app = FastAPI(
    title=settings.SERVICE_NAME,
    version=settings.SERVICE_VERSION,
    description="Backend core de Vinevault",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS_LIST,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Request-ID"],
)
app.add_middleware(RequestCorrelationMiddleware)

setup_exception_handlers(app)

app.include_router(iam_router.router)
app.include_router(device_router, dependencies=[Depends(authorize_space_request)])
app.include_router(alert_router, dependencies=[Depends(authorize_space_request)])
app.include_router(edge_router)
app.include_router(organization_router)
app.include_router(space_router, dependencies=[Depends(authorize_space_request)])
app.include_router(user_context_router, dependencies=[Depends(authorize_space_request)])
app.include_router(threshold_router, dependencies=[Depends(authorize_space_request)])
app.include_router(telemetry_router)
app.include_router(wine_cellar_router, dependencies=[Depends(authorize_space_request)])
app.include_router(inventory_export_router, dependencies=[Depends(authorize_space_request)])
app.include_router(intelligence_router, dependencies=[Depends(authorize_space_request)])
app.include_router(autocomplete_router, dependencies=[Depends(authorize_inventory_autocomplete)])
app.include_router(assistant_router)
app.include_router(subscription_router)
app.include_router(profile_router)
app.include_router(analytics_router, dependencies=[Depends(authorize_space_request)])


@app.get("/")
async def root():
    return {
        "service": settings.SERVICE_NAME,
        "version": settings.SERVICE_VERSION,
        "environment": settings.ENVIRONMENT,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["Operations"], summary="Health check del servicio")
async def health_check():
    """Return dependency health without exposing credentials or provider details."""
    database_status = "ok"
    try:
        async with asyncio.timeout(3):
            async with AsyncSessionLocal() as session:
                await session.execute(text("SELECT 1"))
    except Exception as exc:  # A health endpoint must not leak connection details.
        database_status = "error"
        log_event(logger, logging.WARNING, "database.health.failed", error_type=type(exc).__name__)

    payload = {
        "status": "ok" if database_status == "ok" else "degraded",
        "service": settings.SERVICE_NAME,
        "version": settings.SERVICE_VERSION,
        "environment": settings.ENVIRONMENT,
        "revision": settings.deployment_revision,
        "checks": {
            "database": database_status,
            "ai": {
                "deepseek_configured": bool(settings.DEEPSEEK_API_KEY.strip()),
                "gemini_configured": bool(settings.GEMINI_API_KEY.strip()),
                "gemini": {
                    "enabled": settings.GEMINI_ENABLED,
                    "status": settings.gemini_configuration_status,
                    "mode": "enabled" if settings.gemini_configuration_status == "configured" else "contingency",
                    "provider_checked": False,
                },
            },
        },
    }
    if database_status != "ok":
        return JSONResponse(status_code=503, content=payload)
    return payload
