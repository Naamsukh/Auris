"""Test harness: a scratch database per session, migrated, with the real roles.

Two things here are load-bearing and easy to get wrong:

1. Environment variables are set before anything imports `backend.app.*`, because
   `get_settings()` is `lru_cache`d — a late import would freeze the developer's
   own settings into the test run.
2. The runtime roles are created here rather than relying on
   `docker/initdb/01-app-roles.sql`, which Postgres only runs on a fresh volume.
   Tests must work against an existing dev database too.
"""

import asyncio
import os
import uuid

import asyncpg
import pytest

PG_HOST = os.environ.get("TEST_PG_HOST", "localhost")
PG_PORT = int(os.environ.get("TEST_PG_PORT", "5432"))
PG_OWNER = os.environ.get("TEST_PG_OWNER", "auris")
PG_OWNER_PASSWORD = os.environ.get("TEST_PG_OWNER_PASSWORD", "auris")

TEST_DB = f"auris_test_{uuid.uuid4().hex[:8]}"
_HOST_PART = f"{PG_HOST}:{PG_PORT}"
APP_URL = f"postgresql+asyncpg://auris_app:auris_app@{_HOST_PART}/{TEST_DB}"
OPERATOR_URL = f"postgresql+asyncpg://auris_operator:auris_operator@{_HOST_PART}/{TEST_DB}"
OWNER_URL = f"postgresql+asyncpg://{PG_OWNER}:{PG_OWNER_PASSWORD}@{_HOST_PART}/{TEST_DB}"

os.environ["APP_ENV"] = "local"
os.environ["DATABASE_URL"] = APP_URL
os.environ["OPERATOR_DATABASE_URL"] = OPERATOR_URL
os.environ["MIGRATIONS_DATABASE_URL"] = OWNER_URL

RUNTIME_ROLES = ("auris_app", "auris_operator")


async def _admin_connect(database: str = "postgres") -> asyncpg.Connection:
    return await asyncpg.connect(
        host=PG_HOST,
        port=PG_PORT,
        user=PG_OWNER,
        password=PG_OWNER_PASSWORD,
        database=database,
    )


async def _create_scratch_database() -> None:
    conn = await _admin_connect()
    try:
        for role in RUNTIME_ROLES:
            await conn.execute(
                f"DO $$ BEGIN IF NOT EXISTS "
                f"(SELECT FROM pg_roles WHERE rolname = '{role}') THEN "
                f"CREATE ROLE {role} LOGIN PASSWORD '{role}'; END IF; END $$;"
            )
        await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


async def _drop_scratch_database() -> None:
    conn = await _admin_connect()
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def scratch_database() -> str:
    """Create a migrated scratch database, drop it when the session ends.

    Synchronous on purpose: Alembic's env.py calls `asyncio.run`, which cannot be
    nested inside an already-running loop.
    """
    asyncio.run(_create_scratch_database())

    from alembic import command
    from alembic.config import Config

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(repo_root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(repo_root, "backend", "alembic"))
    command.upgrade(cfg, "head")

    yield TEST_DB

    asyncio.run(_drop_scratch_database())


@pytest.fixture
async def app_engine(scratch_database):
    """Async engine bound to the app role — the one RLS constrains.

    Carries the same tenant-stamping hook the application installs. Without it,
    row-level security would deny every row and the suite would fail for a reason
    that has nothing to do with the code under test.

    Per-test rather than shared because asyncpg connections belong to the event
    loop that opened them, and each test gets a fresh loop.
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    from backend.app.database import install_tenant_stamp

    engine = create_async_engine(APP_URL, future=True)
    install_tenant_stamp(engine)
    yield engine
    await engine.dispose()


@pytest.fixture
async def app_sessions(app_engine, operator_engine, monkeypatch):
    """Point the application's session factories at this test's engines."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    import backend.app.database as database_module

    monkeypatch.setattr(
        database_module,
        "AsyncSessionLocal",
        async_sessionmaker(app_engine, expire_on_commit=False),
    )
    monkeypatch.setattr(
        database_module,
        "OperatorSessionLocal",
        async_sessionmaker(operator_engine, expire_on_commit=False),
    )
    return app_engine


@pytest.fixture
async def operator_engine(scratch_database):
    """Async engine bound to the operator role, for cross-tenant paths."""
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(OPERATOR_URL, future=True)
    yield engine
    await engine.dispose()


@pytest.fixture
async def owner_engine(scratch_database):
    """Async engine bound to the migration owner — used to seed and inspect."""
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(OWNER_URL, future=True)
    yield engine
    await engine.dispose()


@pytest.fixture
async def make_tenant(owner_engine):
    """Create a tenant with one property, returning (tenant_id, property_id).

    Seeded as the owner so the fixture works before and after row-level security
    lands, and so tests can then exercise the app role against known-good data.
    """
    import uuid as _uuid

    from sqlalchemy import text

    async def _make(*, phone_number: str | None = None, name: str = "Test Hotel"):
        tenant_id = _uuid.uuid4()
        property_id = _uuid.uuid4()
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO tenants (id, apaleo_account_code, name) VALUES (:id, :code, :name)"
                ),
                {"id": tenant_id, "code": _uuid.uuid4().hex[:10].upper(), "name": name},
            )
            await conn.execute(
                text(
                    "INSERT INTO properties "
                    "(id, tenant_id, apaleo_property_id, name, phone_number) "
                    "VALUES (:id, :tenant_id, :apaleo_id, :name, :phone)"
                ),
                {
                    "id": property_id,
                    "tenant_id": tenant_id,
                    "apaleo_id": _uuid.uuid4().hex[:8].upper(),
                    "name": name,
                    "phone": phone_number,
                },
            )
        return tenant_id, property_id

    return _make
