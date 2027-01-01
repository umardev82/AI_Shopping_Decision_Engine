"""Celery app: Redis broker, one task that runs a job row, and the beat schedule.

    celery -A app.workers.celery_app worker --pool=threads --concurrency=4
    celery -A app.workers.celery_app beat
"""
import asyncio
import threading
from collections.abc import Coroutine
from functools import lru_cache
from typing import Any
from uuid import UUID

from celery import Celery

from app.core.config import get_settings

celery = Celery("shopping", broker=get_settings().redis_url)
celery.conf.update(
    task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    task_default_queue="sde", timezone="UTC", broker_connection_retry_on_startup=True,
    # Longer than any job, so a running job is not delivered twice.
    broker_transport_options={"visibility_timeout": 900, "socket_connect_timeout": 2, "socket_timeout": 10},
    # Expired ticks are dropped, so they do not pile up while no worker is running.
    beat_schedule={
        "heartbeat": {"task": "sde.heartbeat", "schedule": 15.0, "options": {"expires": 14}},
        "housekeeping": {"task": "sde.housekeeping", "schedule": 60.0, "options": {"expires": 55}},
    },
)


@lru_cache
def _loop() -> asyncio.AbstractEventLoop:
    """One event loop per worker process: database and Redis connections belong to a loop."""
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, name="async", daemon=True).start()
    return loop


_lock = threading.Lock()


def _run(c: Coroutine[Any, Any, Any]) -> Any:
    with _lock:
        loop = _loop()
    return asyncio.run_coroutine_threadsafe(c, loop).result()


@celery.task(name="sde.run_job")
def run_job(job_id: str) -> None:
    from app.workers.queue import claim, dispatch_later, run_one

    async def go():
        job = await claim(UUID(job_id))
        # None means another delivery of the same message already took it.
        if job and (delay := await run_one(job)):
            await dispatch_later(job.id, delay)
    _run(go())


@celery.task(name="sde.heartbeat")
def heartbeat() -> None:
    from app.workers.housekeeping import beat
    _run(beat())


@celery.task(name="sde.housekeeping")
def housekeeping() -> None:
    from app.workers.housekeeping import tidy
    _run(tidy())
