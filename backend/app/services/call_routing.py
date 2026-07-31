"""Which hotel did the caller reach?

The dialed number is the answer, and it is the only signal an inbound call gives
us about the tenant — so this lookup is where a phone call acquires its identity.
It has to run before any tenant is known, which is why it uses the operator
session; the number is unique across all properties, so it resolves to exactly
one hotel or to nothing.

An unrecognised number gets no agent. Falling back to a default hotel would mean
answering strangers' calls with some customer's identity and logging the
conversation into their account.
"""

import uuid
from dataclasses import dataclass

from loguru import logger
from sqlalchemy import select

from ..models.tenant import STATUS_CONNECTED, Property, Tenant
from ..tenancy import operator_session


@dataclass(frozen=True)
class RoutedProperty:
    """A snapshot of the property, taken before any tenant scope exists.

    A detached copy rather than the ORM row on purpose: the operator session
    closes as soon as the lookup is done, and the rest of the call runs under the
    tenant's own scope.
    """

    tenant_id: uuid.UUID
    property_id: uuid.UUID
    name: str
    timezone: str
    personality_key: str
    business_facts: str | None
    provider: str


async def route_by_dialed_number(dialed_number: str) -> RoutedProperty | None:
    """Resolve the hotel that owns `dialed_number`, if any."""
    if not dialed_number:
        return None

    async with operator_session() as session:
        prop = (
            await session.execute(select(Property).where(Property.phone_number == dialed_number))
        ).scalar_one_or_none()

        if prop is None:
            logger.warning("inbound call to an unassigned number — refusing")
            return None

        # A hotelier who uninstalled the app keeps their number until we reclaim
        # it; their agent must stop answering in the meantime.
        owner = await session.get(Tenant, prop.tenant_id)
        if owner is None or owner.status != STATUS_CONNECTED:
            logger.warning("inbound call for a disconnected workspace — refusing")
            return None

        return RoutedProperty(
            tenant_id=prop.tenant_id,
            property_id=prop.id,
            name=prop.name,
            timezone=prop.timezone,
            personality_key=prop.personality_key,
            business_facts=prop.business_facts,
            provider=prop.provider,
        )


async def load_property(tenant_id: uuid.UUID, property_id: uuid.UUID) -> RoutedProperty | None:
    """Load a property by id for a call whose tenant is already known.

    Used by the media-stream endpoint after it verifies a call token: the token
    says which hotel, and this reads that hotel's current configuration rather
    than trusting anything that travelled in the URL.
    """
    async with operator_session() as session:
        prop = (
            await session.execute(
                select(Property).where(Property.id == property_id, Property.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if prop is None:
            return None

        owner = await session.get(Tenant, tenant_id)
        if owner is None or owner.status != STATUS_CONNECTED:
            return None

        return RoutedProperty(
            tenant_id=prop.tenant_id,
            property_id=prop.id,
            name=prop.name,
            timezone=prop.timezone,
            personality_key=prop.personality_key,
            business_facts=prop.business_facts,
            provider=prop.provider,
        )
