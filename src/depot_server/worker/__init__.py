from celery import Celery
from celery.schedules import crontab

from depot_server.config import config

app = Celery("depot_server", broker=config.celery.broker_url)
app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "asset.sweep_unreferenced": {"task": "asset.sweep_unreferenced", "schedule": 3600},
        "asset.purge_bin": {"task": "asset.purge_bin", "schedule": crontab(hour=3, minute=0)},
    },
)

from depot_server.worker import asset_tasks  # noqa: E402,F401  (registers tasks)
