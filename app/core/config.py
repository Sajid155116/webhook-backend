from functools import lru_cache

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Webhook Infrastructure Platform"
    app_env: str = "development"
    app_debug: bool = False
    app_secret_key: str = Field(default="change-me", min_length=8)
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://webhook:webhook@postgres:5432/webhook_platform"
    redis_url: str = "redis://redis:6379/0"
    rabbitmq_url: str = "amqp://guest:guest@rabbitmq:5672/"
    rabbitmq_management_url: str = "http://rabbitmq:15672"
    rabbitmq_user: str = "guest"
    rabbitmq_password: str = "guest"

    celery_broker_url: str = "amqp://guest:guest@rabbitmq:5672/"
    celery_result_backend: str = "redis://redis:6379/1"

    jwt_secret_key: str = Field(default="change-me-jwt", min_length=8)
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 7

    encryption_key: str = Field(default="change-me-encryption-key-must-be-replaced", min_length=16)
    event_payload_max_bytes: int = 262144
    event_type_max_length: int = 128
    idempotency_key_max_length: int = 255
    endpoint_timeout_default: int = 10
    endpoint_timeout_max: int = 30
    endpoint_max_headers: int = 50
    endpoint_max_header_value_length: int = 4096
    endpoint_config_max_bytes: int = 65536
    delivery_max_attempts: int = 5
    delivery_retry_initial_seconds: int = 5
    delivery_retry_multiplier: float = 2
    delivery_retry_max_seconds: int = 900
    delivery_lease_seconds: int = 90
    delivery_response_max_bytes: int = 65536
    delivery_request_max_bytes: int = 65536
    delivery_allow_private_destinations: bool = False
    delivery_signature_tolerance_seconds: int = 300

    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    cookie_domain: str | None = None
    csrf_header_name: str = "X-CSRF-Token"

    cors_origins: str = "http://localhost:3100"

    admin_email: str | None = None
    admin_password: str | None = None
    admin_full_name: str = "Platform Admin"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_development(self) -> bool:
        return self.app_env.lower() in {"development", "dev", "local"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
