import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest
from kombu.exceptions import OperationalError
from redis.exceptions import ConnectionError as RedisDown
from sqlalchemy import select, update

from app.core import cache
from app.core.errors import AppError
from app.core.redis import redis
from app.models import Job, SearchSession
from app.services.extraction.fetcher import RedisThrottle
from app.workers import housekeeping, queue

BODY = {"query": "Black formal shoes under 25000, size 42"}


async def test_every_job_is_sent_once_after_commit(client, db, monkeypatch):
    sent = []
    monkeypatch.setattr(queue, "_send", lambda jid, delay=0: sent.append(jid))
    await client.post("/api/search", json=BODY)
    assert sent == list(await db.scalars(select(Job.id)))


async def test_broker_failure_keeps_the_job_and_housekeeping_sends_it(client, db, monkeypatch):
    def down(*_):
        raise OperationalError("no broker")
    monkeypatch.setattr(queue, "_send", down)
    r = await client.post("/api/search", json=BODY)
    assert r.status_code == 202
    sent = []
    monkeypatch.setattr(queue, "_send", lambda jid, delay=0: sent.append(jid))
    await housekeeping.tidy()
    assert sent == []  # still fresh: its own message may be on the way
    await db.execute(update(Job).values(run_after=datetime.now(UTC) - timedelta(minutes=1)))
    await db.commit()
    await housekeeping.tidy()
    assert len(sent) == 1
    # The same message delivered twice at once runs the job once.
    got = await asyncio.gather(queue.claim(sent[0]), queue.claim(sent[0]))
    assert sum(j is not None for j in got) == 1


async def test_lost_worker_never_leaves_a_search_running_for_ever(client, db):
    sid = (await client.post("/api/search", json=BODY)).json()["session_id"]
    await db.execute(update(Job).values(status="running", attempts=3, locked_at=datetime.now(UTC) - timedelta(hours=1)))
    await db.commit()
    await housekeeping.tidy()
    db.expire_all()
    assert (await db.get(SearchSession, sid)).status == "failed"


async def test_counter_window_and_cache_expiry(db):
    for _ in range(2):
        await cache.rate_limit("t", 2, timedelta(seconds=1))
    with pytest.raises(AppError) as e:
        await cache.rate_limit("t", 2, timedelta(seconds=1))
    assert e.value.status == 429
    await cache.cache_set("k", {"a": 1}, timedelta(seconds=1))
    assert await cache.cache_get("k") == {"a": 1}
    await asyncio.sleep(1.1)
    await cache.rate_limit("t", 2, timedelta(seconds=1))
    assert await cache.cache_get("k") is None


async def test_redis_down_is_a_clear_message(client, db, monkeypatch):
    async def down(*_, **__):
        raise RedisDown("down")
    for f in ("get", "set", "eval", "ping"):
        monkeypatch.setattr(redis, f, down)
    assert await cache.cache_get("k") is None
    r = await client.post("/api/search", json=BODY)
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable"
    h = (await client.get("/api/health")).json()
    assert h["status"] == "degraded" and h["database"] and not h["redis"]


async def test_workers_share_the_gap_between_shop_requests(db):
    a, b = RedisThrottle(), RedisThrottle()
    waits = sorted(await asyncio.gather(*(t.reserve("shopify", 0.4) for t in (a, b, a, b))))
    assert waits[0] == 0 and all(abs(w - i * .4) < .15 for i, w in enumerate(waits))
    await a.back_off("other", 5)
    t = time.monotonic()
    assert 4.5 < await b.reserve("other", 1) <= 5 and time.monotonic() - t < 1
