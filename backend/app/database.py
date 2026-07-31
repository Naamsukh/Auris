from collections.abc import AsyncIterator

from loguru import logger
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings
from .tenancy import current_tenant_id

settings = get_settings()

# The app's engine. Bound to a non-owner role so the row-level security policies
# added in the RLS migration actually constrain it (owners and superusers bypass
# RLS silently). Schema changes belong to Alembic, which connects as the owner.
engine = create_async_engine(settings.database_url, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

# Separate engine for the handful of legitimately cross-tenant operations: the
# OAuth install/refresh path and mapping an inbound phone number to its property.
# Isolation is enforced by which role connects, not by a session variable the app
# could flip, so a SQL-injection foothold can't switch itself into operator mode.
_operator_url = settings.operator_database_url or settings.database_url
if not settings.operator_database_url:
    logger.warning(
        "OPERATOR_DATABASE_URL unset — operator sessions fall back to the app role. "
        "Cross-tenant lookups will be blocked once RLS is enabled."
    )
operator_engine = create_async_engine(_operator_url, echo=False, future=True)
OperatorSessionLocal = async_sessionmaker(
    operator_engine, expire_on_commit=False, class_=AsyncSession
)


def install_tenant_stamp(target_engine) -> None:  # type: ignore[no-untyped-def]
    """Stamp the current tenant onto every transaction an engine opens.

    The row-level security policies compare `tenant_id` against this setting, so
    it has to be present on every transaction — and there is usually more than
    one per request. `chat_service` commits mid-turn, and SQLAlchemy silently
    opens a fresh transaction for the next statement; setting the variable once in
    a request dependency would leave that second transaction unstamped, and its
    writes would be rejected. Hooking `begin` instead means every transaction gets
    stamped, including the ones nobody wrote code for.

    `set_config(..., true)` rather than `SET LOCAL` because asyncpg cannot bind
    parameters to `SET`, and a tenant id has no business being interpolated into
    SQL text. The `true` makes it transaction-local, so nothing leaks to the next
    checkout of a pooled connection.

    Exposed as a function so any engine bound to the app role gets the same
    behaviour — including the ones the test suite creates, where an engine without
    this hook would silently be denied every row.
    """

    @event.listens_for(target_engine.sync_engine, "begin")
    def _stamp_tenant_on_transaction(connection) -> None:  # type: ignore[no-untyped-def]
        tenant_id = current_tenant_id.get()
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id) if tenant_id else ""},
        )


install_tenant_stamp(engine)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session


async def assert_app_role() -> None:
    """Fail fast if the app connects as a role that bypasses row-level security.

    A superuser, a `BYPASSRLS` role, or the owner of the tenant tables silently
    ignores every RLS policy, which turns the database backstop into a no-op
    while every query still looks correct. Outside local development that is a
    boot-blocking misconfiguration, not a warning.
    """
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT rolsuper OR rolbypassrls AS unconstrained, current_user "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).first()

    if row is None:  # pragma: no cover — current_user always has a pg_roles row
        raise RuntimeError("could not resolve the current database role")

    unconstrained, role = row
    if not unconstrained:
        logger.info("database role {} is subject to row-level security", role)
        return

    message = (
        f"database role {role!r} bypasses row-level security (superuser or BYPASSRLS). "
        "Point DATABASE_URL at the non-owner app role."
    )
    if settings.app_env == "local":
        logger.warning("{} — allowed in local development only", message)
    else:
        raise RuntimeError(message)
