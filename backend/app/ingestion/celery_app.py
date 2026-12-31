"""Redis-backed parser tasks; PostgreSQL remains the source of truth."""

from celery import Celery

from app.ingestion.settings import QUEUE, broker_url

celery_app = Celery("worksphere", broker=broker_url(), include=["app.ingestion.tasks"])
celery_app.conf.update(
    task_default_queue=QUEUE,
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=5,
    broker_transport_options={
        "visibility_timeout": 3600,
        "socket_connect_timeout": 3,
        "socket_timeout": 5,
    },
    task_soft_time_limit=840,
    task_time_limit=900,
    beat_schedule={
        "automation": {
            "task": "worksphere.automation",
            "schedule": 30.0,
            "options": {"queue": QUEUE, "expires": 25},
        },
        "connectors": {
            "task": "worksphere.connectors",
            "schedule": 30.0,
            "options": {"queue": QUEUE, "expires": 25},
        },
        "phase7-recover": {
            "task": "worksphere.phase7.reconcile",
            "schedule": 30.0,
            "options": {"queue": QUEUE, "expires": 25},
        },
    },
)
