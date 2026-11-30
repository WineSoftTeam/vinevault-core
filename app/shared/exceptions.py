from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from fastapi.exceptions import RequestValidationError
import logging
from app.core.observability import log_event
from app.shared.quota_policy import QuotaExceededError, QuotaResourceNotFoundError
from app.subscriptions.domain.errors import SubscriptionError
from app.profile.domain.errors import ProfileError

class IAMException(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


logger = logging.getLogger(__name__)


def operational_failure(request: Request, exc: Exception, *, code: str, status_code: int, message: str):
    correlation = getattr(request.state, "request_id", None)
    log_event(logger, logging.ERROR, code, request_id=correlation, error_type=type(exc).__name__)
    return JSONResponse(status_code=status_code, content={"detail": {
        "code": code, "message": message, "request_id": correlation,
    }}, headers={"X-Request-ID": correlation} if correlation else {})

def setup_exception_handlers(app: FastAPI):
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        log_event(logger, logging.WARNING, "http.validation.failed",
                  reason="invalid_telemetry" if request.url.path == "/api/v1/edges/devices/telemetry" else "invalid_request")
        # FastAPI's default includes input/ctx, which may echo passwords or arbitrary IoT payloads.
        return JSONResponse(status_code=422, content={"detail": [
            {"type": error["type"], "loc": list(error["loc"]), "msg": "Invalid request value"}
            for error in exc.errors()
        ]})

    @app.exception_handler(SQLAlchemyError)
    async def database_error_handler(request: Request, exc: SQLAlchemyError):
        return operational_failure(request, exc, code="database.unavailable", status_code=503,
                                   message="El servicio de datos no está disponible temporalmente.")

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        return operational_failure(request, exc, code="internal.error", status_code=500,
                                   message="No se pudo completar la solicitud.")

    @app.exception_handler(ProfileError)
    async def profile_exception_handler(request: Request, exc: ProfileError):
        return JSONResponse(status_code=exc.status_code, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(SubscriptionError)
    async def subscription_exception_handler(request: Request, exc: SubscriptionError):
        return JSONResponse(status_code=exc.status_code, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(QuotaResourceNotFoundError)
    async def quota_resource_missing_handler(request: Request, exc: QuotaResourceNotFoundError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(QuotaExceededError)
    async def quota_exception_handler(request: Request, exc: QuotaExceededError):
        return JSONResponse(status_code=403, content={"detail": {
            "code": exc.code, "message": exc.message, "current": exc.current, "limit": exc.limit,
        }})

    @app.exception_handler(IAMException)
    async def iam_exception_handler(request: Request, exc: IAMException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message}
        )
    
    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, exc: IntegrityError):
        log_event(logger, logging.WARNING, "database.integrity_conflict", error_type=type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "Database integrity error"}
        )
