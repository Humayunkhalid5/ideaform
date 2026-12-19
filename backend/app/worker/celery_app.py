from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "ideaform",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.worker.tasks", "app.worker.admin_tasks"],
)

celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=1800,
    task_soft_time_limit=1500,
    broker_connection_retry_on_startup=True,
    task_default_queue="ideaform",
    # account and admin jobs (exports, purges, emails) never wait behind long analyses:
    # run a worker for them with `celery -A app.worker.celery_app worker -Q admin`
    task_routes={"ideaform.admin.*": {"queue": "admin"}},
    beat_schedule={
        "purge-deleted-accounts": {"task": "ideaform.admin.purge_deleted", "schedule": crontab(hour=3, minute=0)},
        "auto-close-tickets": {"task": "ideaform.admin.auto_close_tickets", "schedule": crontab(hour=3, minute=30)},
        "cleanup-exports": {"task": "ideaform.admin.cleanup_exports", "schedule": crontab(hour=4, minute=0)},
    },
)


@celery_app.task(name="ideaform.ping")
def ping() -> str:
    return "pong"
