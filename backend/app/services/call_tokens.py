"""Short-lived tokens that tell the media-stream endpoint whose call it is.

The provider dials a WebSocket URL we hand it, and that URL is the only channel
carrying per-call configuration. It used to carry the configuration directly —
`?personality=&cid=&peer=` — which anyone who found the endpoint could set for
themselves, driving our STT, LLM, and TTS budget with a config of their choosing.
Now it carries a signed token and nothing else, and the pipeline reads the
configuration from the property row.

The URL is not a secret: it appears in TwiML, which is visible in the provider's
console and request logs. So the token is built to survive being seen:

* Five-minute life, because a provider connects the stream within seconds.
* A distinct audience, so it can never be replayed as a panel session.
* `call_sid` bound in, which `CallContext.matches_provider_call` checks against
  the id the provider announces in its `start` event — a leaked token then only
  works for a call the provider has already connected.
* Single use, tracked by `jti`.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from ..config import get_settings

CALL_TOKEN_TTL = timedelta(minutes=5)
_ALGORITHM = "HS256"
_AUDIENCE = "auris-call"

# Spent token ids. Bounded so a flood of connections can't grow it without limit;
# eviction is by insertion order, which is close enough to expiry order given the
# five-minute life. Process-local: with more than one worker a token could be
# replayed once per worker, which is noted as the limit of this defence — the
# call_sid binding is what holds in that case.
_MAX_TRACKED = 4096
_spent_jtis: dict[str, datetime] = {}


class CallTokenError(RuntimeError):
    """The call token is missing, malformed, expired, replayed, or not ours."""


@dataclass(frozen=True)
class CallClaims:
    tenant_id: uuid.UUID
    property_id: uuid.UUID
    call_sid: str | None
    direction: str
    peer: str | None
    jti: str
    # Overrides the property's configured voice for this one call. Only set for
    # test calls placed from the panel; inbound calls always use the hotel's own.
    personality: str | None = None


def _secret() -> str:
    secret = get_settings().session_jwt_secret
    if not secret:
        raise CallTokenError("SESSION_JWT_SECRET is not set — cannot sign call tokens")
    return secret


def issue(
    *,
    tenant_id: uuid.UUID,
    property_id: uuid.UUID,
    direction: str,
    call_sid: str | None = None,
    peer: str | None = None,
    personality: str | None = None,
) -> str:
    """Mint a call token.

    `call_sid` is None for outbound calls, where the provider assigns the id only
    once the call exists — those tokens are bound by their five-minute life and
    single use alone.
    """
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "aud": _AUDIENCE,
        "iat": now,
        "exp": now + CALL_TOKEN_TTL,
        "jti": uuid.uuid4().hex,
        "tenant_id": str(tenant_id),
        "property_id": str(property_id),
        "direction": direction,
    }
    if call_sid:
        claims["call_sid"] = call_sid
    if peer:
        claims["peer"] = peer
    if personality:
        # Inside the token rather than on the URL: signed, so it cannot be
        # rewritten by anyone who sees the stream address.
        claims["personality"] = personality
    return jwt.encode(claims, _secret(), algorithm=_ALGORITHM)


def verify(token: str, *, single_use: bool = True) -> CallClaims:
    """Verify a call token and mark it spent."""
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[_ALGORITHM],
            audience=_AUDIENCE,
            options={"require": ["exp", "iat", "jti", "tenant_id", "property_id"]},
        )
    except jwt.PyJWTError as exc:
        raise CallTokenError(f"invalid call token: {exc}") from exc

    jti = str(claims["jti"])
    if single_use:
        if jti in _spent_jtis:
            # The URL leaked and someone tried it again.
            raise CallTokenError("call token has already been used")
        if len(_spent_jtis) >= _MAX_TRACKED:
            _spent_jtis.pop(next(iter(_spent_jtis)))
        _spent_jtis[jti] = datetime.now(UTC)

    try:
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
        property_id = uuid.UUID(str(claims["property_id"]))
    except (ValueError, TypeError) as exc:
        raise CallTokenError("call token carries unusable ids") from exc

    return CallClaims(
        tenant_id=tenant_id,
        property_id=property_id,
        call_sid=claims.get("call_sid"),
        direction=str(claims.get("direction") or "inbound"),
        peer=claims.get("peer"),
        jti=jti,
        personality=claims.get("personality"),
    )


def reset_spent_tokens() -> None:
    """Clear the spent-token set (tests)."""
    _spent_jtis.clear()
