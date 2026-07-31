"""Tenants, properties, and a tenant_id on every table that holds tenant data.

`tenant_id` is NOT NULL everywhere with no server default, so there is no such
thing as an unscoped row: code that forgets to stamp a tenant fails loudly at
insert time instead of quietly creating data nobody can see. Existing rows are
deleted rather than backfilled — this is the finance-product data the hotel pivot
replaces, and inventing a tenant to own it would be worse than dropping it.

The scoping columns arrive with indexes and, on faqs and calls, a composite
(tenant_id, property_id) index. For FAQ retrieval that index is not an
optimization but the correctness fix: it prunes to one property before the vector
distance runs, where the HNSW index dropped in 0001 would have post-filtered and
could return nothing for a property whose rows sit outside the global top-k.

Revision ID: 0002_tenancy
Revises: 0001_initial
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0002_tenancy"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RUNTIME_ROLES = ("auris_app", "auris_operator")

# (table, has_property_id) — every table holding tenant-owned data.
SCOPED_TABLES: tuple[tuple[str, bool], ...] = (
    ("faqs", True),
    ("bookings", True),
    ("calls", True),
    ("chat_sessions", True),
    ("call_transcripts", False),
    ("chat_messages", False),
)


def _grant_runtime_privileges(tables: Sequence[str]) -> None:
    """Grant DML on newly created tables.

    0001 set ALTER DEFAULT PRIVILEGES for these roles, so this is belt-and-braces
    for deployments whose defaults were set by a different owner role.
    """
    for role in RUNTIME_ROLES:
        grants = "\n".join(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {role};" for table in tables
        )
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                {grants}
              END IF;
            END $$;
            """
        )


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("apaleo_account_code", sa.String(length=32), nullable=False, unique=True),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="connected"),
        sa.Column("refresh_token_enc", sa.Text(), nullable=True),
        sa.Column("access_token_enc", sa.Text(), nullable=True),
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "session_min_iat",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("to_timestamp(0)"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "properties",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("apaleo_property_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("phone_number", sa.String(length=32), nullable=True, unique=True),
        sa.Column("provider", sa.String(length=16), nullable=False, server_default="twilio"),
        sa.Column("personality_key", sa.String(length=32), nullable=False, server_default="grace"),
        sa.Column("business_facts", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "tenant_id", "apaleo_property_id", name="uq_properties_tenant_apaleo_id"
        ),
    )
    op.create_index("ix_properties_tenant_id", "properties", ["tenant_id"])

    # Pre-pivot rows have no tenant that could own them. Children first, so foreign
    # keys stay satisfied while the tables empty.
    for table in (
        "chat_messages",
        "chat_sessions",
        "call_transcripts",
        "calls",
        "bookings",
        "faqs",
    ):
        op.execute(f"DELETE FROM {table}")

    for table, has_property in SCOPED_TABLES:
        op.add_column(
            table,
            sa.Column(
                "tenant_id",
                UUID(as_uuid=True),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
        )
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
        if has_property:
            op.add_column(
                table,
                sa.Column(
                    "property_id",
                    UUID(as_uuid=True),
                    sa.ForeignKey("properties.id", ondelete="CASCADE"),
                    nullable=False,
                ),
            )
            op.create_index(f"ix_{table}_property_id", table, ["property_id"])

    op.create_index("ix_faqs_tenant_property", "faqs", ["tenant_id", "property_id"])
    op.create_index("ix_calls_tenant_property", "calls", ["tenant_id", "property_id"])

    _grant_runtime_privileges(("tenants", "properties"))


def downgrade() -> None:
    op.drop_index("ix_calls_tenant_property", table_name="calls")
    op.drop_index("ix_faqs_tenant_property", table_name="faqs")

    for table, has_property in SCOPED_TABLES:
        if has_property:
            op.drop_index(f"ix_{table}_property_id", table_name=table)
            op.drop_column(table, "property_id")
        op.drop_index(f"ix_{table}_tenant_id", table_name=table)
        op.drop_column(table, "tenant_id")

    op.drop_index("ix_properties_tenant_id", table_name="properties")
    op.drop_table("properties")
    op.drop_table("tenants")
