"""Tenants and properties — the two tables everything else hangs off.

A tenant is one Apaleo account, identified by the `account_code` claim in the
tokens Apaleo issues. Apaleo grants consent at the account level, so that claim
is the natural tenant key: one OAuth connection, one row here.

A property is one hotel inside that account. The voice agent is configured per
property, because a chain running three hotels needs three phone numbers, three
FAQ sets, and three sets of facts under a single login.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

# Tenant lifecycle. A tenant goes to "disconnected" when Apaleo refuses to
# refresh its token, which is the only signal we get that a hotelier uninstalled
# the app — Apaleo sends no uninstall webhook.
STATUS_CONNECTED = "connected"
STATUS_DISCONNECTED = "disconnected"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    apaleo_account_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=STATUS_CONNECTED, server_default=STATUS_CONNECTED
    )

    # Apaleo credentials, Fernet-encrypted at rest. The refresh token is the
    # long-lived secret; the access token is cached only to avoid refreshing on
    # every request during its one-hour life.
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Global logout watermark: reject session tokens issued before this.
    session_min_iat: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.to_timestamp(0)
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Property(Base):
    """One hotel. Its phone number is what routes an inbound call to a tenant."""

    __tablename__ = "properties"
    __table_args__ = (
        UniqueConstraint("tenant_id", "apaleo_property_id", name="uq_properties_tenant_apaleo_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    apaleo_property_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC", server_default="UTC"
    )

    # E.164, assigned by an operator once a number is provisioned. Unique across
    # all tenants because it is the lookup key for inbound calls; null until then,
    # which is why the agent isn't reachable the moment a hotel installs the app.
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    provider: Mapped[str] = mapped_column(
        String(16), nullable=False, default="twilio", server_default="twilio"
    )

    personality_key: Mapped[str] = mapped_column(
        String(32), nullable=False, default="grace", server_default="grace"
    )
    # Free text spliced into the voice prompt: hours, location, amenities, policies.
    # Replaces the hardcoded facts the pre-pivot prompt carried.
    business_facts: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
