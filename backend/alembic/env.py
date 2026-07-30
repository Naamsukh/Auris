"""Alembic environment.

Migrations connect as the table owner (`auris`), which is a different role from
the one the app uses at runtime. That split is what lets row-level security
constrain the app: an owner bypasses its own tables' policies, so the app must
not be the owner, and DDL must not run as the app.
"""

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from backend.app.config import get_settings
from backend.app.database import Base
from backend.app.models import (  # noqa: F401  register every mapper for autogenerate
    booking,
    call,
    chat,
    faq,
    tenant,
    transcript,
)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    url = os.environ.get("MIGRATIONS_DATABASE_URL") or get_settings().migrations_database_url
    if url:
        return url
    # Local convenience only: without an owner URL configured, fall back to the
    # app URL so `alembic upgrade head` still works on a dev machine.
    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_migrations(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async_migrations() -> None:
    engine = create_async_engine(_database_url(), echo=False, future=True)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(_run_async_migrations())
