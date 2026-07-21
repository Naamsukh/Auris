from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings

settings = get_settings()

engine = create_async_engine(settings.database_url, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db() -> None:
    from sqlalchemy import text

    from .models import booking, call, chat, faq, transcript  # noqa: F401  register mappers

    async with engine.begin() as conn:
        # pgvector must exist before create_all builds the faqs.embedding column.
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_backfill_columns)
        # HNSW cosine index for fast ANN search. Exact scan is instant at this
        # corpus size, so this is cheap insurance that keeps queries fast as the
        # FAQ set grows. IF NOT EXISTS makes re-runs a no-op.
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS faqs_embedding_hnsw "
                "ON faqs USING hnsw (embedding vector_cosine_ops)"
            )
        )
        # create_all only builds indexes for brand-new tables; `calls` already
        # existed when call_id was added via _LATE_COLUMNS, so index it here too.
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_calls_call_id ON calls (call_id)")
        )


# Columns added after a table's first deploy. `create_all` only creates missing
# tables, never alters existing ones, and this project has no migration tool, so
# we add late columns idempotently here via a plain Postgres `ADD COLUMN`; the
# inspector guard makes re-runs a no-op.
_LATE_COLUMNS: dict[str, dict[str, str]] = {
    "bookings": {"caller_context": "TEXT"},
    "calls": {"call_id": "VARCHAR(16)", "full_transcript": "TEXT"},
}


def _backfill_columns(conn) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    existing_tables = set(inspector.get_table_names())
    for table, columns in _LATE_COLUMNS.items():
        if table not in existing_tables:
            continue  # create_all just made it with all columns present
        present = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl_type in columns.items():
            if name not in present:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl_type}"))
