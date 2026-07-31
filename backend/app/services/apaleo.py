"""Apaleo Connect: the OAuth 2.0 authorization-code flow, and the token checks.

Apaleo grants consent per *account*, and puts that account's code in the tokens it
issues as the `account_code` claim. That claim is our tenant key, so the checks in
here are the boundary of the whole tenancy model: a token accepted too loosely
means one hotelier's session pointing at another hotelier's data.

Two rules follow from that, and both are load-bearing:

* The signing algorithm is pinned to RS256 and the key comes from Apaleo's JWKS.
  Without pinning, a token signed with `alg: none` — or with our own symmetric
  session secret — would verify.
* Identity comes from the ID token, and is then confirmed against Apaleo's own
  account endpoint. An access token is a credential for calling an API, not a
  statement about who is logged in, so it isn't trusted alone to name the tenant.

There is no install webhook: this callback is the install signal. There is no
uninstall webhook either — a refresh that fails with `invalid_grant` is the only
notice we get, which is why `RefreshRejected` is a distinct error from a transient
network failure. See `apaleo.dev/guides/oauth-connection/auth-code-grant.html`.
"""

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import jwt
from jwt import PyJWK
from loguru import logger

from ..config import get_settings

# Least privilege, per Apaleo's certification criteria. `openid`/`profile` identify
# the user who consented, `offline_access` is what makes a refresh token appear at
# all, and the read scopes cover the one-time property sync.
DEFAULT_SCOPES = ("openid", "profile", "offline_access", "account.read", "properties.read")

# Apaleo access tokens live an hour; refresh a minute early so a request that
# passes this check can still finish with a valid token.
_EXPIRY_SKEW = timedelta(seconds=60)
_HTTP_TIMEOUT = httpx.Timeout(10.0)


class ApaleoError(RuntimeError):
    """Any failure talking to Apaleo."""


class RefreshRejected(ApaleoError):
    """Apaleo refused the refresh token — the app was uninstalled or revoked.

    Distinct from a network error or a 5xx on purpose: this is the only signal
    Apaleo gives us for an uninstall, and it is the *only* thing that may
    disconnect a tenant. Treating an outage as an uninstall would disconnect every
    tenant at once.
    """


class TokenValidationError(ApaleoError):
    """A token failed signature, issuer, audience, expiry, or nonce validation."""


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime
    granted_scopes: frozenset[str]
    id_token: str | None = None


@dataclass(frozen=True)
class ApaleoIdentity:
    account_code: str
    subject: str
    name: str | None


@dataclass(frozen=True)
class ApaleoProperty:
    id: str
    name: str
    timezone: str


@dataclass(frozen=True)
class AuthorizationRequest:
    """Everything the panel needs to start a flow and validate its callback."""

    authorize_url: str
    state: str
    nonce: str
    code_verifier: str


def _settings():
    return get_settings()


def generate_authorization_request(redirect_uri: str) -> AuthorizationRequest:
    """Build an authorize URL with PKCE, plus the values the callback must echo."""
    settings = _settings()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )

    query = httpx.QueryParams(
        {
            "response_type": "code",
            "client_id": settings.apaleo_client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(DEFAULT_SCOPES),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return AuthorizationRequest(
        authorize_url=f"{settings.apaleo_identity_url}/connect/authorize?{query}",
        state=state,
        nonce=nonce,
        code_verifier=code_verifier,
    )


def _token_set_from_response(payload: dict) -> TokenSet:
    expires_in = int(payload.get("expires_in", 3600))
    return TokenSet(
        access_token=payload["access_token"],
        refresh_token=payload.get("refresh_token"),
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
        granted_scopes=frozenset((payload.get("scope") or "").split()),
        id_token=payload.get("id_token"),
    )


async def _post_token(form: dict[str, str]) -> dict:
    settings = _settings()
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        response = await client.post(
            f"{settings.apaleo_identity_url}/connect/token",
            data=form,
            auth=(settings.apaleo_client_id, settings.apaleo_client_secret),
            headers={"Accept": "application/json"},
        )

    if response.status_code == 400:
        # Only a definitive `invalid_grant` means the grant is gone for good.
        error = ""
        try:
            error = (response.json() or {}).get("error", "")
        except ValueError:
            pass
        if error == "invalid_grant":
            raise RefreshRejected("Apaleo rejected the grant (revoked or uninstalled)")
        raise ApaleoError(f"Apaleo token endpoint rejected the request: {error or '400'}")

    if response.status_code >= 500:
        raise ApaleoError(f"Apaleo token endpoint is unavailable (HTTP {response.status_code})")
    if response.status_code != 200:
        raise ApaleoError(f"unexpected response from Apaleo token endpoint: {response.status_code}")

    return response.json()


async def exchange_code(code: str, code_verifier: str, redirect_uri: str) -> TokenSet:
    return _token_set_from_response(
        await _post_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
            }
        )
    )


async def refresh_tokens(refresh_token: str) -> TokenSet:
    """Exchange a refresh token. Raises RefreshRejected only on `invalid_grant`."""
    return _token_set_from_response(
        await _post_token({"grant_type": "refresh_token", "refresh_token": refresh_token})
    )


_JWKS_TTL = timedelta(hours=1)
_jwks_keys: dict[str, PyJWK] = {}
_jwks_fetched_at: datetime | None = None


def reset_jwks_cache() -> None:
    """Drop the cached signing keys (tests, and identity-URL changes)."""
    global _jwks_fetched_at
    _jwks_keys.clear()
    _jwks_fetched_at = None


async def _fetch_jwks() -> None:
    """Load Apaleo's signing keys over httpx.

    Deliberately not PyJWT's `PyJWKClient`: it fetches with blocking `urllib`,
    which would stall the event loop — and therefore live call audio — for the
    duration of an HTTP round trip.
    """
    global _jwks_fetched_at
    url = f"{_settings().apaleo_identity_url}/.well-known/openid-configuration/jwks"
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        response = await client.get(url, headers={"Accept": "application/json"})
    if response.status_code != 200:
        raise ApaleoError(f"could not fetch Apaleo signing keys (HTTP {response.status_code})")

    keys: dict[str, PyJWK] = {}
    for entry in (response.json() or {}).get("keys", []):
        kid = entry.get("kid")
        if not kid:
            continue
        try:
            keys[kid] = PyJWK.from_dict(entry)
        except jwt.PyJWTError:
            logger.warning("skipping an unusable Apaleo JWKS entry (kid {})", kid)

    if not keys:
        raise ApaleoError("Apaleo returned no usable signing keys")

    _jwks_keys.clear()
    _jwks_keys.update(keys)
    _jwks_fetched_at = datetime.now(UTC)


async def _signing_key(kid: str) -> PyJWK:
    """Resolve a key id, refetching once if it's unknown — then fail closed.

    Key rotation means an unseen `kid` is expected occasionally, but an unlimited
    refetch would let a forged token with a random `kid` drive traffic at Apaleo.
    One retry, then refuse; never fall back to accepting the token unverified.
    """
    stale = _jwks_fetched_at is None or datetime.now(UTC) - _jwks_fetched_at > _JWKS_TTL
    if stale or kid not in _jwks_keys:
        await _fetch_jwks()

    key = _jwks_keys.get(kid)
    if key is None:
        raise TokenValidationError(f"Apaleo has no signing key for kid {kid!r}")
    return key


async def verify_id_token(id_token: str, expected_nonce: str) -> ApaleoIdentity:
    """Validate the ID token and read the tenant identity out of it.

    Every check here has a specific attack behind it: algorithm pinning stops a
    forged `alg` from being accepted, the audience check stops a token minted for a
    different Apaleo client being replayed at us, and the nonce ties the token to
    the browser that started this particular flow.
    """
    settings = _settings()
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as exc:
        raise TokenValidationError(f"Apaleo ID token is malformed: {exc}") from exc

    kid = header.get("kid")
    if not kid:
        raise TokenValidationError("Apaleo ID token carries no key id")

    signing_key = await _signing_key(str(kid))

    try:
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.apaleo_client_id,
            issuer=settings.apaleo_identity_url,
            options={"require": ["exp", "iat", "aud", "iss", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenValidationError(f"Apaleo ID token failed validation: {exc}") from exc

    nonce = claims.get("nonce")
    if not nonce or not secrets.compare_digest(str(nonce), expected_nonce):
        raise TokenValidationError("Apaleo ID token nonce does not match this login attempt")

    account_code = claims.get("account_code")
    if not account_code:
        raise TokenValidationError("Apaleo ID token carries no account_code claim")

    return ApaleoIdentity(
        account_code=str(account_code),
        subject=str(claims["sub"]),
        name=claims.get("name"),
    )


async def get_current_account(access_token: str) -> tuple[str, str | None]:
    """Ask Apaleo which account this token belongs to. Returns (code, name).

    Cross-check for the ID token's claim: it proves the access token we just
    received really does act on the account we are about to bind the session to.
    """
    settings = _settings()
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        response = await client.get(
            f"{settings.apaleo_api_url}/account/v1/accounts/current",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    if response.status_code != 200:
        raise ApaleoError(
            f"could not read the current Apaleo account (HTTP {response.status_code})"
        )

    payload = response.json() or {}
    code = payload.get("code") or payload.get("accountCode")
    if not code:
        raise ApaleoError("Apaleo account response carries no account code")
    return str(code), payload.get("name")


async def list_properties(access_token: str) -> list[ApaleoProperty]:
    settings = _settings()
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        response = await client.get(
            f"{settings.apaleo_api_url}/inventory/v1/properties",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            params={"pageSize": 200},
        )
    if response.status_code != 200:
        raise ApaleoError(f"could not list Apaleo properties (HTTP {response.status_code})")

    properties = []
    for item in (response.json() or {}).get("properties", []):
        if not item.get("id"):
            logger.warning("skipping an Apaleo property with no id")
            continue
        properties.append(
            ApaleoProperty(
                id=str(item["id"]),
                name=str(item.get("name") or item["id"]),
                timezone=str(item.get("timeZone") or "UTC"),
            )
        )
    return properties


def is_expired(expires_at: datetime | None) -> bool:
    if expires_at is None:
        return True
    return expires_at <= datetime.now(UTC) + _EXPIRY_SKEW
