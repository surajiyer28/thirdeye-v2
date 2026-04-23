import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Database — prefer explicit DATABASE_URL if set; otherwise compose from parts
    database_url: str | None = None
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "thirdeye"
    postgres_password: str = "thirdeye_dev"
    postgres_db: str = "thirdeye"

    # Redis
    redis_url: str = "redis://localhost:6379"

    # ChromaDB
    chroma_host: str = "localhost"
    chroma_port: int = 8001

    # AI APIs
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    google_application_credentials: str = ""

    # Auth
    secret_key: str = "dev-secret-change-me-in-production"
    access_token_expire_hours: int = 24
    jwt_algorithm: str = "HS256"

    # Email (Resend) — not wired in Phase 1
    resend_api_key: str = ""
    email_sender: str = "noreply@thirdeye.app"
    frontend_url: str = "http://localhost:3000"

    # Firebase push notifications — not wired in Phase 1
    firebase_credentials: str = ""

    # App config
    app_host: str = "0.0.0.0"
    app_port: int = 8080
    debug: bool = True
    log_level: str = "INFO"

    # Camera config
    camera_fps: float = 0.033
    max_cameras: int = 4

    # Alert thresholds
    critical_threshold: int = 80
    warning_threshold: int = 50
    immediate_alert_threshold: int = 60
    activity_detection_threshold: int = 40

    # Triage config
    triage_tier2_score_threshold: int = 4
    dedup_similarity_threshold: float = 0.92
    dedup_window_hours: int = 24

    # File uploads
    upload_dir: str = "uploads"
    max_upload_size_mb: int = 500

    @property
    def postgres_url_async(self) -> str:
        if self.database_url:
            return self.database_url
        if self.postgres_host.startswith("/"):
            return (
                f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
                f"@/{self.postgres_db}?host={self.postgres_host}"
            )
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def postgres_url_sync(self) -> str:
        # Used by Alembic (psycopg2). Derived from the async URL for consistency.
        if self.database_url and self.database_url.startswith("postgresql+asyncpg://"):
            return self.database_url.replace(
                "postgresql+asyncpg://", "postgresql+psycopg2://", 1
            )
        if self.postgres_host.startswith("/"):
            return (
                f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
                f"@/{self.postgres_db}?host={self.postgres_host}"
            )
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.google_application_credentials and not os.environ.get(
        "GOOGLE_APPLICATION_CREDENTIALS"
    ):
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = s.google_application_credentials
    return s


settings = get_settings()
