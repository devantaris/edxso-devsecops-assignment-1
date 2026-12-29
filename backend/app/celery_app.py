from celery import Celery
from celery.signals import setup_logging

from app.config import get_settings
from app.logging_config import configure_logging

settings = get_settings()

celery_app = Celery(
    "edxso_studio",
    broker=settings.redis_url,
    include=["app.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Delivery & crash safety: acknowledge only after task completion, fetch 1 job at a time.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 600},
    task_track_started=True,
)


@setup_logging.connect
def on_celery_setup_logging(**_kwargs) -> None:
    configure_logging("edxso-studio-worker")
