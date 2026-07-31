"""Sign in with Apaleo — which is also how the app gets installed.

Apaleo sends no install webhook, so the callback below is the install signal: the
first time an account completes the flow we create its tenant and sync its
properties; every later time is an ordinary login for a tenant we already know.

Both endpoints are guarded by the internal key rather than being public, because
the admin panel's server side drives the flow. That keeps the Apaleo client secret
and the OAuth exchange on the backend, and keeps the browser holding nothing but
our own session cookie.
"""

import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ...config import get_settings
from ...models.tenant import STATUS_CONNECTED, Property, Tenant
from ...security import SessionClaims
from ...services import apaleo, session_tokens, token_store

router = APIRouter(prefix="/auth", tags=["auth"])


async def require_internal_key(
    x_internal_key: Annotated[str | None, Header(alias="X-Internal-Key")] = None,
) -> None:
    """Only the admin panel's server side may drive the OAuth flow."""
    settings = get_settings()
    if (
        not settings.internal_api_key
        or not x_internal_key
        or not secrets.compare_digest(x_internal_key, settings.internal_api_key)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or missing internal key"
        )


class StartResponse(BaseModel):
    authorize_url: str
    state: str
    nonce: str
    code_verifier: str


class ExchangeRequest(BaseModel):
    code: str = Field(min_length=1)
    code_verifier: str = Field(min_length=1)
    redirect_uri: str = Field(min_length=1)
    nonce: str = Field(min_length=1)


class PropertyOut(BaseModel):
    id: uuid.UUID
    apaleo_property_id: str
    name: str
    timezone: str
    phone_number: str | None
    personality_key: str
    has_phone_number: bool


class TenantOut(BaseModel):
    id: uuid.UUID
    account_code: str
    name: str | None


class ExchangeResponse(BaseModel):
    session_token: str
    tenant: TenantOut
    properties: list[PropertyOut]


class MeResponse(BaseModel):
    tenant: TenantOut
    properties: list[PropertyOut]


def _property_out(prop: Property) -> PropertyOut:
    return PropertyOut(
        id=prop.id,
        apaleo_property_id=prop.apaleo_property_id,
        name=prop.name,
        timezone=prop.timezone,
        phone_number=prop.phone_number,
        personality_key=prop.personality_key,
        has_phone_number=prop.phone_number is not None,
    )


@router.get(
    "/apaleo/start", response_model=StartResponse, dependencies=[Depends(require_internal_key)]
)
async def start_apaleo_login(redirect_uri: str) -> StartResponse:
    """Return an authorize URL plus the values the callback must prove it knows."""
    settings = get_settings()
    if not settings.apaleo_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Apaleo Connect is not configured on this deployment",
        )

    request = apaleo.generate_authorization_request(redirect_uri)
    return StartResponse(
        authorize_url=request.authorize_url,
        state=request.state,
        nonce=request.nonce,
        code_verifier=request.code_verifier,
    )


@router.post(
    "/apaleo/exchange",
    response_model=ExchangeResponse,
    dependencies=[Depends(require_internal_key)],
)
async def exchange_apaleo_code(payload: ExchangeRequest) -> ExchangeResponse:
    """Complete the flow: verify the tokens, upsert the tenant, issue a session."""
    from ...database import OperatorSessionLocal

    try:
        tokens = await apaleo.exchange_code(
            payload.code, payload.code_verifier, payload.redirect_uri
        )
    except apaleo.RefreshRejected as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Apaleo rejected this code") from exc
    except apaleo.ApaleoError as exc:
        logger.warning("Apaleo code exchange failed: {}", exc)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "could not complete Apaleo sign-in"
        ) from exc

    if not tokens.id_token:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Apaleo returned no ID token — cannot establish identity"
        )
    if not tokens.refresh_token:
        # Without `offline_access` the app would stop working an hour after install,
        # which Apaleo's certification explicitly tests for.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Apaleo granted no refresh token — the offline_access scope is required",
        )

    missing = {"openid", "offline_access"} - tokens.granted_scopes
    if missing and tokens.granted_scopes:
        # A consent screen can return a subset of what was asked for. Better to fail
        # the install with a clear reason than to half-work later.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Apaleo did not grant the required scopes: {', '.join(sorted(missing))}",
        )

    try:
        identity = await apaleo.verify_id_token(tokens.id_token, payload.nonce)
    except apaleo.TokenValidationError as exc:
        logger.warning("Apaleo ID token rejected: {}", exc)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Apaleo sign-in could not be verified"
        ) from None

    # Cross-check the claim against Apaleo itself: this proves the access token we
    # just received really acts on the account we are about to bind a session to.
    try:
        account_code, account_name = await apaleo.get_current_account(tokens.access_token)
    except apaleo.ApaleoError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "could not confirm the Apaleo account"
        ) from exc

    if not secrets.compare_digest(account_code, identity.account_code):
        logger.error(
            "Apaleo account mismatch: id_token says {}, API says {}",
            identity.account_code,
            account_code,
        )
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Apaleo account could not be confirmed")

    try:
        properties = await apaleo.list_properties(tokens.access_token)
    except apaleo.ApaleoError as exc:
        logger.warning("could not sync Apaleo properties: {}", exc)
        properties = []

    async with OperatorSessionLocal() as session:
        async with session.begin():
            # ON CONFLICT so two concurrent installs of the same account converge on
            # one tenant rather than one of them failing.
            await session.execute(
                pg_insert(Tenant)
                .values(
                    id=uuid.uuid4(),
                    apaleo_account_code=account_code,
                    name=account_name,
                    status=STATUS_CONNECTED,
                )
                .on_conflict_do_update(
                    index_elements=[Tenant.apaleo_account_code],
                    set_={"name": account_name, "status": STATUS_CONNECTED},
                )
            )
            tenant = (
                await session.execute(
                    select(Tenant).where(Tenant.apaleo_account_code == account_code)
                )
            ).scalar_one()

            token_store.store_tokens(tenant, tokens)
            await _sync_properties(session, tenant.id, properties)

            rows = (
                (
                    await session.execute(
                        select(Property)
                        .where(Property.tenant_id == tenant.id)
                        .order_by(Property.name)
                    )
                )
                .scalars()
                .all()
            )

            response = ExchangeResponse(
                session_token=session_tokens.issue(tenant.id, identity.subject),
                tenant=TenantOut(id=tenant.id, account_code=account_code, name=tenant.name),
                properties=[_property_out(row) for row in rows],
            )

    logger.info("Apaleo sign-in completed for account {}", account_code)
    return response


async def _sync_properties(session, tenant_id: uuid.UUID, properties) -> None:
    """Mirror Apaleo's property list, preserving anything we own.

    Name and timezone come from Apaleo, but phone_number, personality_key, and
    business_facts are ours — an operator assigns the number and the hotel writes
    the facts, so a re-sync must never overwrite them.
    """
    if not properties:
        return

    existing = {
        row.apaleo_property_id: row
        for row in (await session.execute(select(Property).where(Property.tenant_id == tenant_id)))
        .scalars()
        .all()
    }

    for item in properties:
        current = existing.get(item.id)
        if current is None:
            session.add(
                Property(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    apaleo_property_id=item.id,
                    name=item.name,
                    timezone=item.timezone,
                )
            )
        else:
            current.name = item.name
            current.timezone = item.timezone


@router.get("/me", response_model=MeResponse)
async def read_me(claims: SessionClaims) -> MeResponse:
    """Who am I, and which hotels can I switch between? Drives the panel shell."""
    from ...database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        tenant = await session.get(Tenant, claims.tenant_id)
        if tenant is None:  # pragma: no cover — require_session already checked
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown workspace")

        rows = (
            (
                await session.execute(
                    select(Property).where(Property.tenant_id == tenant.id).order_by(Property.name)
                )
            )
            .scalars()
            .all()
        )

    return MeResponse(
        tenant=TenantOut(id=tenant.id, account_code=tenant.apaleo_account_code, name=tenant.name),
        properties=[_property_out(row) for row in rows],
    )
