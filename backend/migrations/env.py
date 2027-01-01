import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.models import Base


def run(conn):
    context.configure(connection=conn, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def main():
    e = create_async_engine(get_settings().database_url)
    async with e.connect() as c:
        await c.run_sync(run)
        await c.commit()
    await e.dispose()


asyncio.run(main())
