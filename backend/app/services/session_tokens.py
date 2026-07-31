"""Our own session tokens — issued after Apaleo authenticates a hotelier.

Deliberately not Apaleo's tokens: those are API credentials with an hour's life,
and handing one to a browser would expose a hotelier's whole PMS. This is a
separate, short-lived assertion that carries only what request handling needs —
which tenant, and which Apaleo user.

Stateless tokens can't be revoked one by one, so revocation is a watermark:
`Tenant.session_min_iat` is bumped when a tenant disconnects, and any token issued
before it stops being accepted. The `iat` claim below is what that compares
against, and `require_session` in security.py is where the comparison happens.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from ..config import get_settings

SESSION_TTL = timedelta(hours=24)
_ALGORITHM = "HS256"
# Audience separates a panel session from a call token minted with the same secret,
# so one can never be replayed as the other.
_AUDIENCE = "auris-session"


class SessionTokenError(RuntimeError):
    """The session token is missing, malformed, expired, or not ours."""


@dataclass(frozen=True)
class SessionClaims:
    tenant_id: uuid.UUID
    subject: str
    issued_at: datetime


def _secret() -> str:
    secret = get_settings().session_jwt_secret
    if not secret:
        raise SessionTokenError("SESSION_JWT_SECRET is not set — cannot issue or verify sessions")
    return secret


def issue(tenant_id: uuid.UUID, subject: str) -> str:
    """Mint a session token. No display name or email: it would end up in logs."""
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": subject,
            "tenant_id": str(tenant_id),
            "aud": _AUDIENCE,
            "iat": now,
            "exp": now + SESSION_TTL,
            "jti": uuid.uuid4().hex,
        },
        _secret(),
        algorithm=_ALGORITHM,
    )


def verify(token: str) -> SessionClaims:
    """Verify a session token's signature and claims.

    The algorithm is pinned: without it, a token could name its own algorithm and
    a `none`-signed forgery would be accepted.
    """
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[_ALGORITHM],
            audience=_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "tenant_id"]},
        )
    except jwt.PyJWTError as exc:
        raise SessionTokenError(f"invalid session token: {exc}") from exc

    try:
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
    except (ValueError, TypeError) as exc:
        raise SessionTokenError("session token carries an unusable tenant_id") from exc

    return SessionClaims(
        tenant_id=tenant_id,
        subject=str(claims["sub"]),
        issued_at=datetime.fromtimestamp(int(claims["iat"]), tz=UTC),
    )
