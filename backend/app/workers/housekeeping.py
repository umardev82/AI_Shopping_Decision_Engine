"""Periodic work, started by Celery beat."""
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.cache import cache_set
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Retailer
from app.workers.handlers import purge_expired_photos
from app.workers.queue import dispatch, enqueue, recover_stuck, resend_waiting

HEARTBEAT = "worker:heartbeat"


async def beat() -> None:
    await cache_set(HEARTBEAT, {"at": datetime.now(UTC).isoformat()}, timedelta(seconds=45))


async def tidy() -> None:
    async with SessionLocal() as db:
        await purge_expired_photos(db)
        await recover_stuck(db)
        s = get_settings()
        if s.data_mode == "live" and s.storefront_enabled:
            bucket = int(time.time() // (12 * 3600))
            for r in await db.scalars(select(Retailer).where(Retailer.policy_status == "approved", Retailer.is_demo.is_(False))):
                await enqueue(db, "index", f"index:{r.id}:{bucket}", {"retailer_id": str(r.id)})
        await db.commit()
        await dispatch(db)
        await resend_waiting(db)
