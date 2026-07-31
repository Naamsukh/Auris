"""Operator endpoints — our own cross-tenant tooling, not a tenant-facing API.

Phone numbers are provisioned by us, not self-served, so assigning one to a hotel
happens here. These routes run on the operator database role, which is the only
role allowed to see across tenants; the admin panel proxy refuses to forward
`/operator/*` at all, so a hotelier's browser cannot reach them even with a valid
session.

Every action logs its tenant so there is an audit trail of who we touched.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from loguru import logger
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from ...models.tenant import Property, Tenant
from ...security import require_operator_key

router = APIRouter(
    prefix="/operator", tags=["operator"], dependencies=[Depends(require_operator_key)]
)

SUPPORTED_PROVIDERS = ("twilio", "telnyx")


class TenantSummary(BaseModel):
    id: uuid.UUID
    account_code: str
    name: str | None
    status: str
    property_count: int


class PropertySummary(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    apaleo_property_id: str
    name: str
    timezone: str
    phone_number: str | None
    provider: str


class AssignPhoneNumber(BaseModel):
    phone_number: str = Field(min_length=8, max_length=32)
    provider: str = "twilio"

    @field_validator("phone_number")
    @classmethod
    def _must_be_e164(cls, value: str) -> str:
        # Inbound routing matches the dialed number verbatim, so the stored form has
        # to be the one the provider sends: E.164.
        if not value.startswith("+") or not value[1:].isdigit():
            raise ValueError("phone_number must be E.164, e.g. +49301234567")
        return value

    @field_validator("provider")
    @classmethod
    def _known_provider(cls, value: str) -> str:
        if value not in SUPPORTED_PROVIDERS:
            raise ValueError(f"provider must be one of {', '.join(SUPPORTED_PROVIDERS)}")
        return value


@router.get("/tenants", response_model=list[TenantSummary])
async def list_tenants() -> list[TenantSummary]:
    from ...database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        rows = (
            await session.execute(
                select(Tenant, func.count(Property.id))
                .outerjoin(Property, Property.tenant_id == Tenant.id)
                .group_by(Tenant.id)
                .order_by(Tenant.created_at)
            )
        ).all()

    return [
        TenantSummary(
            id=tenant.id,
            account_code=tenant.apaleo_account_code,
            name=tenant.name,
            status=tenant.status,
            property_count=count,
        )
        for tenant, count in rows
    ]


@router.get("/tenants/{tenant_id}/properties", response_model=list[PropertySummary])
async def list_tenant_properties(tenant_id: uuid.UUID) -> list[PropertySummary]:
    from ...database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        if await session.get(Tenant, tenant_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown tenant")
        rows = (
            (
                await session.execute(
                    select(Property).where(Property.tenant_id == tenant_id).order_by(Property.name)
                )
            )
            .scalars()
            .all()
        )

    return [
        PropertySummary(
            id=row.id,
            tenant_id=row.tenant_id,
            apaleo_property_id=row.apaleo_property_id,
            name=row.name,
            timezone=row.timezone,
            phone_number=row.phone_number,
            provider=row.provider,
        )
        for row in rows
    ]


@router.put("/properties/{property_id}/phone-number", response_model=PropertySummary)
async def assign_phone_number(
    property_id: uuid.UUID, payload: AssignPhoneNumber
) -> PropertySummary:
    """Point a provisioned number at a hotel. This is what makes its agent reachable."""
    from ...database import OperatorSessionLocal

    async with OperatorSessionLocal() as session:
        async with session.begin():
            prop = await session.get(Property, property_id)
            if prop is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown property")

            clash = (
                await session.execute(
                    select(Property.id).where(
                        Property.phone_number == payload.phone_number,
                        Property.id != property_id,
                    )
                )
            ).scalar_one_or_none()
            if clash is not None:
                # The number is the routing key for inbound calls, so a duplicate
                # would make it ambiguous which hotel a caller reached.
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "that number is already assigned to another property"
                )

            prop.phone_number = payload.phone_number
            prop.provider = payload.provider
            summary = PropertySummary(
                id=prop.id,
                tenant_id=prop.tenant_id,
                apaleo_property_id=prop.apaleo_property_id,
                name=prop.name,
                timezone=prop.timezone,
                phone_number=prop.phone_number,
                provider=prop.provider,
            )

    logger.info(
        "operator assigned {} ({}) to property {} of tenant {}",
        payload.phone_number,
        payload.provider,
        property_id,
        summary.tenant_id,
    )
    return summary
