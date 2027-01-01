import os
import tempfile

os.environ.update(ENVIRONMENT="test", DATA_MODE="demo", SECRET_KEY="test-secret", ADMIN_TOKEN="test-admin",
                  OPENAI_API_KEY="", TAVILY_API_KEY="", SERPAPI_API_KEY="", FIRECRAWL_API_KEY="", TRYON_PROVIDER="mock",
                  FETCH_INTERVAL_S="0", PRIVATE_STORAGE_DIR=tempfile.mkdtemp(prefix="tryon-test-"),
                  # Database 15, so that tests never touch the app's own keys.
                  REDIS_URL=os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6380/15"),
                  DATABASE_URL=os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://shopping@127.0.0.1:5433/shopping_test"))

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402


@pytest.fixture(scope="session")
async def schema():
    from app.core.db import SessionLocal, engine
    from app.core.seed import seed
    from app.models import Base
    assert engine.url.database.endswith("_test"), "refusing to reset a database that is not a test database"
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    async with SessionLocal() as db:
        await seed(db)
    yield
    await engine.dispose()


@pytest.fixture
async def db(schema, monkeypatch):
    from app.core.redis import redis
    from app.workers import queue
    assert redis.connection_pool.connection_kwargs["db"] == 15
    await redis.flushdb()
    monkeypatch.setattr(queue, "_send", lambda *_: None)  # tests run jobs with drain()
    from app.core.db import SessionLocal
    async with SessionLocal() as s:
        await s.execute(text("TRUNCATE users, products, jobs, app_config, catalog_items RESTART IDENTITY CASCADE"))
        await s.commit()
        yield s


def new_client():
    from app.main import app
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client(db):
    async with new_client() as c:
        yield c


@pytest.fixture
async def other_client(db):
    async with new_client() as c:
        yield c
