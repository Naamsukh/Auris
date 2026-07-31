"""The Apaleo sign-in flow, against a mocked identity server.

The assertions here are the ones that keep one hotelier out of another's account:
a forged or replayed ID token must be refused, the account named in the token must
match what Apaleo's own API reports, and a transient Apaleo outage must never be
mistaken for an uninstall.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import text

from backend.app.services import apaleo, session_tokens, token_store

IDENTITY_URL = "https://identity.apaleo.test"
API_URL = "https://api.apaleo.test"
CLIENT_ID = "auris-test-client"
REDIRECT_URI = "https://panel.auris.test/api/oauth/callback"

_SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_KID = "test-key-1"


def _jwks_payload() -> dict:
    public_numbers = _SIGNING_KEY.public_key().public_numbers()

    def b64(value: int) -> str:
        import base64

        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": _KID,
                "n": b64(public_numbers.n),
                "e": b64(public_numbers.e),
            }
        ]
    }


def make_id_token(
    *,
    nonce: str,
    account_code: str = "HOTELGRP",
    subject: str = "user-123",
    audience: str = CLIENT_ID,
    issuer: str = IDENTITY_URL,
    expires_in: int = 300,
    algorithm: str = "RS256",
    key=None,
) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": subject,
        "aud": audience,
        "iss": issuer,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
        "nonce": nonce,
        "account_code": account_code,
        "name": "Test User",
    }
    return jwt.encode(
        claims,
        key if key is not None else _SIGNING_KEY,
        algorithm=algorithm,
        headers={"kid": _KID},
    )


@pytest.fixture(autouse=True)
def apaleo_settings(monkeypatch):
    """Point the app at the mock Apaleo, with real signing and encryption keys."""
    from cryptography.fernet import Fernet

    from backend.app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("APALEO_IDENTITY_URL", IDENTITY_URL)
    monkeypatch.setenv("APALEO_API_URL", API_URL)
    monkeypatch.setenv("APALEO_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("APALEO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("SESSION_JWT_SECRET", "s" * 40)
    monkeypatch.setenv("INTERNAL_API_KEY", "i" * 40)
    apaleo.reset_jwks_cache()
    yield
    get_settings.cache_clear()
    apaleo.reset_jwks_cache()


@pytest.fixture
def mock_apaleo():
    """Mock the identity server's JWKS endpoint; tests add token/API routes."""
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{IDENTITY_URL}/.well-known/openid-configuration/jwks").respond(
            json=_jwks_payload()
        )
        yield router


@pytest.fixture
async def operator_sessions(operator_engine, monkeypatch):
    """Point token_store's operator session factory at the test database."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    import backend.app.database as database_module

    monkeypatch.setattr(
        database_module,
        "OperatorSessionLocal",
        async_sessionmaker(operator_engine, expire_on_commit=False),
    )
    return operator_engine


# ----- Authorization request -----


def test_authorization_request_uses_pkce_and_random_state():
    first = apaleo.generate_authorization_request(REDIRECT_URI)
    second = apaleo.generate_authorization_request(REDIRECT_URI)

    assert "code_challenge_method=S256" in first.authorize_url
    assert "response_type=code" in first.authorize_url
    assert "offline_access" in first.authorize_url  # or no refresh token is issued
    # State and nonce must be unguessable and unique per attempt, or a login could
    # be replayed against a different browser.
    assert first.state != second.state
    assert first.nonce != second.nonce
    assert first.code_verifier != second.code_verifier
    assert len(first.state) >= 32


# ----- ID token validation -----


async def test_valid_id_token_yields_identity(mock_apaleo):
    token = make_id_token(nonce="nonce-abc", account_code="BERLIN01")
    identity = await apaleo.verify_id_token(token, "nonce-abc")

    assert identity.account_code == "BERLIN01"
    assert identity.subject == "user-123"


async def test_id_token_with_wrong_nonce_is_rejected(mock_apaleo):
    """Binds the token to the browser that started this flow."""
    token = make_id_token(nonce="attacker-nonce")
    with pytest.raises(apaleo.TokenValidationError, match="nonce"):
        await apaleo.verify_id_token(token, "victim-nonce")


async def test_id_token_for_another_client_is_rejected(mock_apaleo):
    """A token minted for a different Apaleo app must not be replayable at us."""
    token = make_id_token(nonce="n", audience="some-other-client")
    with pytest.raises(apaleo.TokenValidationError):
        await apaleo.verify_id_token(token, "n")


async def test_id_token_from_another_issuer_is_rejected(mock_apaleo):
    token = make_id_token(nonce="n", issuer="https://evil.example")
    with pytest.raises(apaleo.TokenValidationError):
        await apaleo.verify_id_token(token, "n")


async def test_expired_id_token_is_rejected(mock_apaleo):
    token = make_id_token(nonce="n", expires_in=-30)
    with pytest.raises(apaleo.TokenValidationError):
        await apaleo.verify_id_token(token, "n")


async def test_id_token_signed_with_the_session_secret_is_rejected(mock_apaleo):
    """Algorithm pinning: an HS256 forgery must not pass an RS256 check."""
    forged = jwt.encode(
        {
            "sub": "attacker",
            "aud": CLIENT_ID,
            "iss": IDENTITY_URL,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            "nonce": "n",
            "account_code": "VICTIM",
        },
        "s" * 40,
        algorithm="HS256",
        headers={"kid": _KID},
    )
    with pytest.raises(apaleo.ApaleoError):
        await apaleo.verify_id_token(forged, "n")


async def test_id_token_signed_by_an_unknown_key_is_rejected(mock_apaleo):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = make_id_token(nonce="n", key=other_key)
    with pytest.raises(apaleo.TokenValidationError):
        await apaleo.verify_id_token(token, "n")


async def test_id_token_without_account_code_is_rejected(mock_apaleo):
    """No account_code means no tenant identity — refuse rather than guess."""
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "u",
            "aud": CLIENT_ID,
            "iss": IDENTITY_URL,
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "nonce": "n",
        },
        _SIGNING_KEY,
        algorithm="RS256",
        headers={"kid": _KID},
    )
    with pytest.raises(apaleo.TokenValidationError, match="account_code"):
        await apaleo.verify_id_token(token, "n")


# ----- Token endpoint behaviour -----


async def test_invalid_grant_is_distinct_from_an_outage(mock_apaleo):
    mock_apaleo.post(f"{IDENTITY_URL}/connect/token").respond(400, json={"error": "invalid_grant"})
    with pytest.raises(apaleo.RefreshRejected):
        await apaleo.refresh_tokens("dead-token")


async def test_server_error_does_not_look_like_an_uninstall(mock_apaleo):
    """A 5xx must not disconnect tenants — that would be an outage-wide outage."""
    mock_apaleo.post(f"{IDENTITY_URL}/connect/token").respond(503, text="unavailable")
    with pytest.raises(apaleo.ApaleoError) as excinfo:
        await apaleo.refresh_tokens("live-token")
    assert not isinstance(excinfo.value, apaleo.RefreshRejected)


async def test_network_failure_does_not_look_like_an_uninstall(mock_apaleo):
    mock_apaleo.post(f"{IDENTITY_URL}/connect/token").mock(
        side_effect=httpx.ConnectError("no route")
    )
    with pytest.raises(httpx.ConnectError):
        await apaleo.refresh_tokens("live-token")


# ----- Token storage -----


def test_encryption_round_trip():
    assert token_store.decrypt(token_store.encrypt("refresh-abc")) == "refresh-abc"


def test_token_encryption_supports_key_rotation(monkeypatch):
    """Rotation must not orphan tokens: a new key encrypts, the old one still reads."""
    from cryptography.fernet import Fernet

    from backend.app.config import get_settings

    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", old_key)
    get_settings.cache_clear()
    ciphertext = token_store.encrypt("refresh-old")

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", f"{new_key},{old_key}")
    get_settings.cache_clear()
    assert token_store.decrypt(ciphertext) == "refresh-old"
    # And new writes use the new primary key.
    assert token_store.decrypt(token_store.encrypt("refresh-new")) == "refresh-new"


def test_refusing_to_store_tokens_without_a_key(monkeypatch):
    from backend.app.config import get_settings

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "")
    get_settings.cache_clear()
    with pytest.raises(token_store.TokenEncryptionUnavailable):
        token_store.encrypt("refresh-abc")


# ----- Refresh under contention -----


async def _seed_tenant_with_expired_token(owner_engine, refresh_token: str) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants "
                "(id, apaleo_account_code, refresh_token_enc, access_token_enc, "
                " access_token_expires_at) "
                "VALUES (:id, :code, :refresh, :access, :expires)"
            ),
            {
                "id": tenant_id,
                "code": uuid.uuid4().hex[:10].upper(),
                "refresh": token_store.encrypt(refresh_token),
                "access": token_store.encrypt("stale-access"),
                "expires": datetime.now(UTC) - timedelta(minutes=5),
            },
        )
    return tenant_id


async def test_concurrent_refresh_calls_apaleo_once(mock_apaleo, owner_engine, operator_sessions):
    """The row lock is what stops a rotated refresh token being burned twice."""
    tenant_id = await _seed_tenant_with_expired_token(owner_engine, "refresh-1")

    calls = 0

    async def slow_token_endpoint(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.15)  # widen the window both callers race through
        return httpx.Response(
            200,
            json={
                "access_token": f"access-{calls}",
                "refresh_token": f"refresh-{calls + 1}",
                "expires_in": 3600,
                "scope": "openid offline_access",
            },
        )

    mock_apaleo.post(f"{IDENTITY_URL}/connect/token").mock(side_effect=slow_token_endpoint)

    results = await asyncio.gather(
        token_store.get_valid_access_token(tenant_id),
        token_store.get_valid_access_token(tenant_id),
    )

    assert calls == 1, "both callers refreshed, so one is holding a rotated-away token"
    assert results[0] == results[1] == "access-1"


async def test_rejected_refresh_disconnects_and_revokes_sessions(
    mock_apaleo, owner_engine, operator_sessions
):
    """An uninstall must both stop API use and invalidate live panel sessions."""
    tenant_id = await _seed_tenant_with_expired_token(owner_engine, "refresh-dead")
    mock_apaleo.post(f"{IDENTITY_URL}/connect/token").respond(400, json={"error": "invalid_grant"})

    session_issued_before = session_tokens.issue(tenant_id, "user-1")
    await asyncio.sleep(1.1)  # session_min_iat has second granularity in the JWT iat

    with pytest.raises(token_store.TenantDisconnected):
        await token_store.get_valid_access_token(tenant_id)

    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT status, refresh_token_enc, session_min_iat FROM tenants WHERE id = :id"
                ),
                {"id": tenant_id},
            )
        ).one()

    assert row.status == "disconnected"
    assert row.refresh_token_enc is None
    # The watermark moved past the token we minted, so that session is now dead.
    claims = session_tokens.verify(session_issued_before)
    assert claims.issued_at < row.session_min_iat


# ----- Session tokens -----


def test_session_token_round_trip():
    tenant_id = uuid.uuid4()
    claims = session_tokens.verify(session_tokens.issue(tenant_id, "user-9"))
    assert claims.tenant_id == tenant_id
    assert claims.subject == "user-9"


def test_session_token_rejects_foreign_signature(monkeypatch):
    from backend.app.config import get_settings

    token = session_tokens.issue(uuid.uuid4(), "user-9")
    monkeypatch.setenv("SESSION_JWT_SECRET", "d" * 40)
    get_settings.cache_clear()
    with pytest.raises(session_tokens.SessionTokenError):
        session_tokens.verify(token)


def test_session_token_rejects_unsigned_forgery():
    """`alg: none` is the classic JWT bypass; the pinned algorithm blocks it."""
    forged = jwt.encode(
        {"sub": "a", "tenant_id": str(uuid.uuid4()), "aud": "auris-session"},
        key="",
        algorithm="none",
    )
    with pytest.raises(session_tokens.SessionTokenError):
        session_tokens.verify(forged)


def test_call_token_cannot_be_used_as_a_session():
    """Audience separation: a 5-minute call token must not open the admin panel."""
    now = datetime.now(UTC)
    call_token = jwt.encode(
        {
            "sub": "call",
            "tenant_id": str(uuid.uuid4()),
            "aud": "auris-call",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        "s" * 40,
        algorithm="HS256",
    )
    with pytest.raises(session_tokens.SessionTokenError):
        session_tokens.verify(call_token)
