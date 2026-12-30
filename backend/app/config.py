from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "edxso-studio-api"
    database_url: str
    redis_url: str

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120

    simulated_duration_min_sec: int = 30
    simulated_duration_max_sec: int = 90
    simulated_failure_rate: float = 0.0
    job_max_attempts: int = 3
    job_stale_grace_sec: int = 30
    job_queue_timeout_sec: int = 3600
    reconcile_interval_sec: int = 15

    seed_demo_users: bool = True
    demo_user_password: str = ""
    synthetic_probe_email: str = "probe-bot@fictional.edxso.demo"
    synthetic_probe_password: str = ""

    app_db_user: str = "edxso_app"
    app_db_password: str = ""
    allow_fault_injection: bool = False
    cors_allow_origin: str = ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
