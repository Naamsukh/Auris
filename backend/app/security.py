import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from .config import get_settings
from .models.tenant import STATUS_CONNECTED, Tenant
from .services import session_tokens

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
