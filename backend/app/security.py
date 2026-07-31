import secrets
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models.tenant import STATUS_CONNECTED, Property, Tenant
from .services import session_tokens
from .tenancy import current_tenant_id

# Name of the cookie the admin panel sets. The panel normally forwards the session
# as a bearer token, but accepting the cookie too keeps direct browser calls (and
# the Swagger UI) working.
SESSION_COOKIE_NAME = "auris_session"


async def require_operator_key(
    x_operator_key: Annotated[str | None, Header(alias="X-Operator-Key")] = None,
) -> None:
    """Guard the operator endpoints — our own tooling, not a tenant-facing API.

    Tenants authenticate with an Apaleo-derived session; this key is only for the
    cross-tenant administration we do ourselves, such as assigning a phone number
    to a property. Compared in constant time so a wrong key leaks nothing about
    how much of it was right.
    """
    settings = get_settings()
    if (
        not settings.operator_api_key
        or not x_operator_key
        or not secrets.compare_digest(x_operator_key, settings.operator_api_key)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing operator key",
        )


def _bearer_or_cookie(request: Request) -> str | None:
    header = request.headers.get("Authorization")
    if header and header.lower().startswith("bearer "):
        return header.split(" ", 1)[1].strip()
    return request.cookies.get(SESSION_COOKIE_NAME)


async def require_session(request: Request) -> session_tokens.SessionClaims:
    """Authenticate a tenant request and confirm the tenant is still connected.

    Both checks live here, in one dependency, on purpose. Session tokens are
    stateless, so the only way a disconnected tenant stops being served is a
    lookup on every request — and if that lookup were a separate dependency, a
    single route that forgot it would keep serving a hotelier who uninstalled the
    app. `session_min_iat` is the revocation watermark: bumping it on the tenant
    invalidates every token issued before that moment.
    """
    token = _bearer_or_cookie(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")

    try:
        claims = session_tokens.verify(token)
    except session_tokens.SessionTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid session") from None

    from .database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        tenant = await session.get(Tenant, claims.tenant_id)

        if tenant is None or tenant.status != STATUS_CONNECTED:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "this workspace is disconnected")
        if claims.issued_at < tenant.session_min_iat:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "session expired, please sign in again"
            )

    return claims


SessionClaims = Annotated[session_tokens.SessionClaims, Depends(require_session)]


async def tenant_context(
    claims: Annotated[session_tokens.SessionClaims, Depends(require_session)],
) -> AsyncIterator[session_tokens.SessionClaims]:
    """Publish the session's tenant for the rest of the request.

    Set before any database session is opened, so the engine's transaction hook
    can stamp it. Reset on the way out, because a request handler shares its
    thread — and its context — with everything that runs after it.
    """
    token = current_tenant_id.set(claims.tenant_id)
    try:
        yield claims
    finally:
        current_tenant_id.reset(token)


async def get_tenant_db(
    _: Annotated[session_tokens.SessionClaims, Depends(tenant_context)],
) -> AsyncIterator[AsyncSession]:
    """A database session that carries the caller's tenant.

    Ordering matters: `tenant_context` is a dependency of this one, so the context
    variable is set before the session opens its first transaction.
    """
    from .database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        yield session


TenantDb = Annotated[AsyncSession, Depends(get_tenant_db)]


async def current_property(
    claims: Annotated[session_tokens.SessionClaims, Depends(tenant_context)],
    db: TenantDb,
    x_property_id: Annotated[str | None, Header(alias="X-Property-Id")] = None,
) -> Property:
    """Resolve which hotel this request is about, and prove the caller owns it.

    The header comes from a cookie the browser can edit, so it grants nothing on
    its own — a property belonging to another tenant is reported as missing
    rather than forbidden, which also avoids confirming that the id exists.
    """
    if not x_property_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "X-Property-Id is required to identify the hotel"
        )

    try:
        property_id = uuid.UUID(x_property_id)
    except ValueError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "X-Property-Id is not a valid id"
        ) from None

    prop = (
        await db.execute(
            select(Property).where(
                Property.id == property_id, Property.tenant_id == claims.tenant_id
            )
        )
    ).scalar_one_or_none()

    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown property")
    return prop


CurrentProperty = Annotated[Property, Depends(current_property)]
