from urllib.parse import quote_plus
from typing import Literal
import re

from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

load_dotenv()


class Settings(BaseSettings):
    DATABASE_URL: str = ""
    DATABASE_HOST: str = "localhost"
    DATABASE_PORT: int = 5432
    DATABASE_NAME: str = "vinevault_core_db"
    DATABASE_USER: str = "postgres"
    DATABASE_PASSWORD: str = "postgres"
    DATABASE_SSL: bool = False

    # Empty by default so a secret is never silently used in a deployment.
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    SERVICE_NAME: str = "vinevault-core"
    SERVICE_VERSION: str = "1.0.0"
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    RENDER_GIT_COMMIT: str = ""
    CORS_ORIGINS: str = "http://localhost:4200,http://127.0.0.1:4200"

    SQLALCHEMY_ECHO: bool = False
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    KAFKA_CONSUMER_GROUP_ID: str = "vinevault-core"

    # Optional development edge seeds. Production values must come from the
    # deployment environment; no device credentials are kept in source code.
    EDGE_DEVICE_1_NAME: str = "edge-lab-1"
    EDGE_DEVICE_1_API_KEY: str = ""
    EDGE_DEVICE_2_NAME: str = "edge-lab-2"
    EDGE_DEVICE_2_API_KEY: str = ""

    BILLING_SERVICE_URL: str = "http://localhost:8001"

    # Gemini AI
    GEMINI_ENABLED: bool = True
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_AUTOCOMPLETE_MODEL: str = ""
    GEMINI_AUTOCOMPLETE_WEB_SEARCH: bool = True
    GEMINI_MAX_OUTPUT_TOKENS: int = 500
    GEMINI_TEMPERATURE: float = 0.0
    GEMINI_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0, le=60)

    WINE_AUTOCOMPLETE_PROVIDER: Literal["deepseek", "gemini"] = "deepseek"
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_MODEL: str = "deepseek-flash"
    DEEPSEEK_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0, le=60)

    @field_validator("ENVIRONMENT", mode="before")
    @classmethod
    def normalize_environment(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def deployment_revision(self) -> str | None:
        """Render supplies this publicly identifiable SHA; never echo arbitrary env input."""
        return self.RENDER_GIT_COMMIT.lower() if re.fullmatch(r"[0-9a-fA-F]{40}", self.RENDER_GIT_COMMIT) else None

    @property
    def gemini_configuration_status(self) -> str:
        if not self.GEMINI_ENABLED:
            return "disabled"
        return "configured" if self.GEMINI_API_KEY.strip() else "not_configured"

    @model_validator(mode="after")
    def validate_production_secret(self) -> "Settings":
        if self.ENVIRONMENT.lower() in {"production", "staging"}:
            insecure_values = {
                "tu_clave_secreta_muy_segura_aqui",
                "mi_clave_secreta_muy_segura",
                "change-me",
            }
            if not self.SECRET_KEY or self.SECRET_KEY in insecure_values or len(self.SECRET_KEY) < 32:
                raise ValueError("SECRET_KEY must be a unique value of at least 32 characters outside development")
        return self

    @property
    def EDGE_DEVICE_SEEDS(self) -> tuple[dict[str, str], ...]:
        configured = (
            {"name": self.EDGE_DEVICE_1_NAME, "api_key": self.EDGE_DEVICE_1_API_KEY},
            {"name": self.EDGE_DEVICE_2_NAME, "api_key": self.EDGE_DEVICE_2_API_KEY},
        )
        return tuple(seed for seed in configured if seed["name"].strip() and seed["api_key"].strip())

    @property
    def ASYNC_DATABASE_URL(self) -> str:
        """Return an async PostgreSQL URL from DATABASE_URL or component parts."""
        if self.DATABASE_URL:
            if self.DATABASE_URL.startswith("postgresql://"):
                return self.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)
            return self.DATABASE_URL

        password = quote_plus(self.DATABASE_PASSWORD)
        return (
            f"postgresql+asyncpg://{self.DATABASE_USER}:{password}"
            f"@{self.DATABASE_HOST}:{self.DATABASE_PORT}/{self.DATABASE_NAME}"
        )

    @property
    def CORS_ORIGINS_LIST(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()
