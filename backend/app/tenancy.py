"""Which tenant the current unit of work belongs to.

Two kinds of code need to say that, and they need different tools:

* Request handlers get it from the session, via the FastAPI dependencies in
  security.py.
* The voice pipeline and background work have no request to hang it on — they
  open their own sessions — so they use `tenant_session()`.

Both funnel into the same context variable, which the engine's transaction hook
reads to stamp `app.tenant_id` on every transaction. That stamp is what the
row-level security policies compare against, so it has to be set for the *whole*
lifetime of the work, not just its first query.

`operator_session()` is the deliberate exception: it yields a session on a
different database role, one whose policy permits cross-tenant reads. Isolation
therefore depends on which role connects, not on a variable this process can
flip, so a stray query cannot promote itself.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy.ext.asyncio import AsyncSession

current_tenant_id: ContextVar[uuid.UUID | None] = ContextVar("current_tenant_id", default=None)


@asynccontextmanager
async def tenant_session(tenant_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
    """A database session scoped to one tenant, for code outside a request."""
    from .database import AsyncSessionLocal

    token = current_tenant_id.set(tenant_id)
    try:
        async with AsyncSessionLocal() as session:
            yield session
    finally:
        current_tenant_id.reset(token)


@asynccontextmanager
async def operator_session() -> AsyncIterator[AsyncSession]:
    """A cross-tenant session, for work that legitimately spans tenants.

    Only three things qualify: finding a tenant by Apaleo account code at
    install, mapping a dialed phone number to its property, and renewing Apaleo
    credentials. Everything else belongs in `tenant_session`.
    """
    from .database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        yield session
