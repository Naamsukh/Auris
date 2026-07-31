"""Storage and renewal of Apaleo credentials.

Refresh tokens are the long-lived key to a hotelier's PMS data, so they are
encrypted at rest with `MultiFernet`: the first configured key encrypts, any
configured key can decrypt, which is what makes key rotation possible without
forcing every tenant to reinstall the app.

Renewal runs under a row lock. Apaleo may rotate the refresh token on use, so two
workers refreshing at once would leave the loser holding a dead token — and
because a dead token looks exactly like an uninstall, that race would disconnect
live tenants. The lock plus a re-read after acquiring it makes the second caller
reuse the token the first one just fetched.
"""

import uuid
from datetime import UTC, datetime

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from loguru import logger
from sqlalchemy import select

from ..config import get_settings
from ..models.tenant import STATUS_DISCONNECTED, Tenant
from . import apaleo


class TokenEncryptionUnavailable(RuntimeError):
    """No usable TOKEN_ENCRYPTION_KEY is configured."""


class TenantDisconnected(RuntimeError):
    """The tenant has no working Apaleo grant — the hotelier uninstalled the app."""


def _cipher() -> MultiFernet:
    keys = get_settings().token_encryption_keys
    if not keys:
        raise TokenEncryptionUnavailable(
            "TOKEN_ENCRYPTION_KEY is not set — refusing to store Apaleo tokens in plaintext"
        )
    try:
        return MultiFernet([Fernet(key.encode()) for key in keys])
    except (ValueError, TypeError) as exc:
        raise TokenEncryptionUnavailable(
            f"TOKEN_ENCRYPTION_KEY is not a valid Fernet key: {exc}"
        ) from exc


def encrypt(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _cipher().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        # Every configured key failed: the ciphertext predates the current key set.
        # The tenant must reconnect; say so plainly rather than looking like a bug.
        raise TokenEncryptionUnavailable(
            "stored Apaleo token cannot be decrypted with any configured key"
        ) from exc


def store_tokens(tenant: Tenant, tokens: apaleo.TokenSet) -> None:
    """Persist a token set on a tenant. Caller owns the transaction.

    A refresh response without a refresh token means Apaleo kept the existing one,
    so the stored value must be left alone rather than overwritten with nothing.
    """
    tenant.access_token_enc = encrypt(tokens.access_token)
    tenant.access_token_expires_at = tokens.expires_at
    if tokens.refresh_token:
        tenant.refresh_token_enc = encrypt(tokens.refresh_token)


async def get_valid_access_token(tenant_id: uuid.UUID) -> str:
    """Return a usable Apaleo access token, refreshing it if needed.

    Runs on the operator engine in its own transaction: this is a cross-tenant
    path (it is how a tenant's credentials get renewed, sometimes from a context
    with no tenant of its own), and it must not join a request transaction that
    may already hold other locks.
    """
    from ..database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        # Set when Apaleo rejects the grant. The disconnect is *data* that has to be
        # committed, so it cannot be raised from inside the transaction below —
        # leaving that block via an exception rolls the transaction back, and the
        # tenant would stay "connected" while every later call re-tried a dead token.
        disconnect_reason: str | None = None
        access_token: str | None = None

        async with session.begin():
            tenant = (
                await session.execute(
                    select(Tenant).where(Tenant.id == tenant_id).with_for_update()
                )
            ).scalar_one_or_none()

            if tenant is None:
                disconnect_reason = f"no tenant {tenant_id}"
            elif tenant.status == STATUS_DISCONNECTED or not tenant.refresh_token_enc:
                disconnect_reason = f"tenant {tenant_id} has no Apaleo grant"
            # Re-read under the lock: another worker may have refreshed while we
            # waited, in which case reusing its token avoids burning ours.
            elif tenant.access_token_enc and not apaleo.is_expired(tenant.access_token_expires_at):
                access_token = decrypt(tenant.access_token_enc)
            else:
                try:
                    tokens = await apaleo.refresh_tokens(decrypt(tenant.refresh_token_enc))
                except apaleo.RefreshRejected:
                    # The only signal Apaleo gives for an uninstall. Drop the dead
                    # credential and invalidate this tenant's live panel sessions.
                    tenant.status = STATUS_DISCONNECTED
                    tenant.refresh_token_enc = None
                    tenant.access_token_enc = None
                    tenant.access_token_expires_at = None
                    tenant.session_min_iat = datetime.now(UTC)
                    disconnect_reason = f"tenant {tenant_id} was disconnected by Apaleo"
                    logger.warning("tenant {} disconnected: Apaleo rejected the refresh", tenant_id)
                else:
                    store_tokens(tenant, tokens)
                    access_token = tokens.access_token

    if disconnect_reason is not None:
        raise TenantDisconnected(disconnect_reason)
    assert access_token is not None  # every other branch set one or the other
    return access_token
