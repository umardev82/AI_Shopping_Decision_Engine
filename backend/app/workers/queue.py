"""Background jobs. Celery delivers them; the jobs table records them.

The row is written in the same transaction as the search or try-on it belongs to, and the message is sent after the commit.
If Redis loses the message or is down at that moment, housekeeping sends it again. A job claimed once cannot be claimed twice,
so repeated messages are harmless.
"""
import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from kombu.exceptions import OperationalError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal
from app.core.redis import RedisError
from app.models import Job

log = logging.getLogger("worker")
MAX_ATTEMPTS = 3
JOB_TIMEOUT_S = 180


async def enqueue(db: AsyncSession, kind: str, dedupe_key: str, payload: dict[str, Any]) -> None:
    """The unique key makes a repeated request harmless. The caller commits, then calls dispatch."""
    jid = await db.scalar(insert(Job).values(kind=kind, dedupe_key=dedupe_key, payload=payload, status="queued", attempts=0)
                          .on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(Job.id))
    if jid:
        db.info.setdefault("jobs", []).append(jid)


def _send(job_id: UUID, delay: float = 0) -> None:
    from app.workers.celery_app import run_job
    run_job.apply_async((str(job_id),), countdown=delay or None, retry=False)


async def dispatch_later(job_id: UUID, delay: float = 0) -> None:
    try:
        await asyncio.to_thread(_send, job_id, delay)
    except (OperationalError, RedisError, OSError) as e:
        log.error("could not send job %s (%s); housekeeping will retry", job_id, type(e).__name__)


async def dispatch(db: AsyncSession) -> None:
    """Send the jobs that this session has just committed."""
    for jid in db.info.pop("jobs", []):
        await dispatch_later(jid)


async def resend_waiting(db: AsyncSession) -> int:
    ids = (await db.scalars(select(Job.id).where(Job.status == "queued", Job.run_after < func.now() - timedelta(seconds=30))
                            .order_by(Job.created_at).limit(200))).all()
    for jid in ids:
        await dispatch_later(jid)
    return len(ids)


async def claim(job_id: UUID | None = None) -> Job | None:
    """Take one job, or the oldest that is ready. SKIP LOCKED keeps workers out of each other's way."""
    q = select(Job.id).where(Job.status == "queued", Job.run_after <= func.now() + timedelta(seconds=1 if job_id else 0))
    if job_id:
        q = q.where(Job.id == job_id)
    async with SessionLocal() as db, db.begin():
        pick = q.order_by(Job.created_at).limit(1).with_for_update(skip_locked=True).scalar_subquery()
        return (await db.scalars(update(Job).where(Job.id == pick).values(
            status="running", attempts=Job.attempts + 1, locked_at=datetime.now(UTC)).returning(Job))).first()


async def run_one(job: Job) -> float | None:
    """Run a claimed job. Returns the delay in seconds when it should run again."""
    from app.workers.handlers import HANDLERS, on_final_failure
    err = delay = None
    try:
        await asyncio.wait_for(HANDLERS[job.kind](job.payload), JOB_TIMEOUT_S)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"[:500]
        log.exception("job %s %s failed (attempt %d)", job.kind, job.id, job.attempts)
    async with SessionLocal() as db, db.begin():
        if not err:
            v = {"status": "done", "last_error": None}
        elif job.attempts < MAX_ATTEMPTS:
            delay = 3.0 * job.attempts
            v = {"status": "queued", "last_error": err, "run_after": datetime.now(UTC) + timedelta(seconds=delay)}
        else:
            v = {"status": "failed", "last_error": err}
        await db.execute(update(Job).where(Job.id == job.id).values(**v))
    if err and delay is None:
        await on_final_failure(job.kind, job.payload)
    return delay


async def recover_stuck(db: AsyncSession) -> None:
    """A worker that died leaves its row running. Queue it again, or give up after the last attempt."""
    from app.workers.handlers import on_final_failure
    stuck = (Job.status == "running", Job.locked_at < datetime.now(UTC) - timedelta(seconds=JOB_TIMEOUT_S + 60))
    await db.execute(update(Job).where(*stuck, Job.attempts < MAX_ATTEMPTS).values(status="queued"))
    lost = (await db.execute(update(Job).where(*stuck).values(status="failed", last_error="worker lost").returning(Job.kind, Job.payload))).all()
    await db.execute(delete(Job).where(Job.status.in_(["done", "failed"]), Job.created_at < datetime.now(UTC) - timedelta(days=7)))
    await db.commit()
    for kind, payload in lost:
        await on_final_failure(kind, payload)


async def drain() -> int:
    """Run everything that is ready now, without Celery. Used by tests."""
    n = 0
    while job := await claim():
        await run_one(job)
        n += 1
    return n
