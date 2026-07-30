"""Constraints on the tenancy schema.

These assertions are the schema's half of tenant isolation: a tenant key that
can't be duplicated, a phone number that can't route to two hotels, and no way
to write a row that belongs to nobody.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


async def _insert_tenant(conn, account_code: str) -> uuid.UUID:
    return (
        await conn.execute(
            text(
                "INSERT INTO tenants (id, apaleo_account_code, name) "
                "VALUES (:id, :code, :name) RETURNING id"
            ),
            {"id": uuid.uuid4(), "code": account_code, "name": f"Hotel {account_code}"},
        )
    ).scalar_one()


async def _insert_property(conn, tenant_id: uuid.UUID, **overrides) -> uuid.UUID:
    params = {
        "id": uuid.uuid4(),
        "tenant_id": tenant_id,
        "apaleo_property_id": overrides.get("apaleo_property_id", "BER"),
        "name": overrides.get("name", "Berlin Mitte"),
        "phone_number": overrides.get("phone_number"),
    }
    return (
        await conn.execute(
            text(
                "INSERT INTO properties (id, tenant_id, apaleo_property_id, name, phone_number) "
                "VALUES (:id, :tenant_id, :apaleo_property_id, :name, :phone_number) RETURNING id"
            ),
            params,
        )
    ).scalar_one()


async def test_account_code_is_unique(owner_engine):
    """One Apaleo account maps to exactly one tenant — it is the tenant key."""
    async with owner_engine.begin() as conn:
        await _insert_tenant(conn, f"DUP{uuid.uuid4().hex[:6]}".upper())

    code = f"SAME{uuid.uuid4().hex[:5]}".upper()
    async with owner_engine.begin() as conn:
        await _insert_tenant(conn, code)

    with pytest.raises(IntegrityError):
        async with owner_engine.begin() as conn:
            await _insert_tenant(conn, code)


async def test_phone_number_is_unique_across_tenants(owner_engine):
    """Inbound routing looks up the dialed number, so two hotels can't share one."""
    number = f"+1555{uuid.uuid4().int % 10_000_000:07d}"

    async with owner_engine.begin() as conn:
        tenant_a = await _insert_tenant(conn, f"A{uuid.uuid4().hex[:7]}".upper())
        await _insert_property(conn, tenant_a, phone_number=number)

    async with owner_engine.begin() as conn:
        tenant_b = await _insert_tenant(conn, f"B{uuid.uuid4().hex[:7]}".upper())
        with pytest.raises(IntegrityError):
            await _insert_property(conn, tenant_b, phone_number=number)


async def test_apaleo_property_id_unique_per_tenant_but_not_globally(owner_engine):
    """Apaleo property ids are only unique inside an account."""
    async with owner_engine.begin() as conn:
        tenant_a = await _insert_tenant(conn, f"C{uuid.uuid4().hex[:7]}".upper())
        await _insert_property(conn, tenant_a, apaleo_property_id="MUC")

    # Same Apaleo id under a different tenant is fine.
    async with owner_engine.begin() as conn:
        tenant_b = await _insert_tenant(conn, f"D{uuid.uuid4().hex[:7]}".upper())
        await _insert_property(conn, tenant_b, apaleo_property_id="MUC")

    # Twice under the same tenant is not.
    async with owner_engine.begin() as conn:
        tenant_c = await _insert_tenant(conn, f"E{uuid.uuid4().hex[:7]}".upper())
        await _insert_property(conn, tenant_c, apaleo_property_id="HAM")
        with pytest.raises(IntegrityError):
            await _insert_property(conn, tenant_c, apaleo_property_id="HAM")


async def test_property_defaults(owner_engine):
    """A freshly synced property is usable but unreachable until a number is assigned."""
    async with owner_engine.begin() as conn:
        tenant_id = await _insert_tenant(conn, f"F{uuid.uuid4().hex[:7]}".upper())
        property_id = await _insert_property(conn, tenant_id)
        row = (
            await conn.execute(
                text(
                    "SELECT timezone, provider, personality_key, phone_number "
                    "FROM properties WHERE id = :id"
                ),
                {"id": property_id},
            )
        ).one()

    assert row.timezone == "UTC"
    assert row.provider == "twilio"
    assert row.personality_key == "grace"
    assert row.phone_number is None


async def test_tenant_defaults(owner_engine):
    """New tenants are connected, and their session watermark starts at the epoch."""
    async with owner_engine.begin() as conn:
        tenant_id = await _insert_tenant(conn, f"G{uuid.uuid4().hex[:7]}".upper())
        row = (
            await conn.execute(
                text("SELECT status, session_min_iat FROM tenants WHERE id = :id"),
                {"id": tenant_id},
            )
        ).one()

    assert row.status == "connected"
    assert row.session_min_iat.year == 1970


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        ("faqs", ("tenant_id", "property_id")),
        ("bookings", ("tenant_id", "property_id")),
        ("calls", ("tenant_id", "property_id")),
        ("chat_sessions", ("tenant_id", "property_id")),
        ("call_transcripts", ("tenant_id",)),
        ("chat_messages", ("tenant_id",)),
    ],
)
async def test_scoping_columns_are_not_nullable(owner_engine, table, columns):
    """No unscoped rows: a forgotten tenant_id must fail at insert, not go unnoticed."""
    async with owner_engine.connect() as conn:
        nullable = dict(
            (
                await conn.execute(
                    text(
                        "SELECT column_name, is_nullable FROM information_schema.columns "
                        "WHERE table_name = :t AND column_name = ANY(:cols)"
                    ),
                    {"t": table, "cols": list(columns)},
                )
            ).all()
        )

    assert nullable == dict.fromkeys(columns, "NO")


async def test_faq_insert_without_tenant_is_rejected(owner_engine):
    """The NOT NULL is the enforcement, so prove it rejects an unstamped write."""
    with pytest.raises(IntegrityError):
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO faqs (question, answer) VALUES (:q, :a)"),
                {"q": "Unowned?", "a": "Should not be insertable."},
            )


async def test_deleting_a_tenant_cascades_to_its_data(owner_engine):
    """Offboarding a hotelier must not leave orphaned guest data behind."""
    async with owner_engine.begin() as conn:
        tenant_id = await _insert_tenant(conn, f"H{uuid.uuid4().hex[:7]}".upper())
        property_id = await _insert_property(conn, tenant_id)
        await conn.execute(
            text(
                "INSERT INTO faqs (tenant_id, property_id, question, answer) "
                "VALUES (:t, :p, :q, :a)"
            ),
            {"t": tenant_id, "p": property_id, "q": "Breakfast?", "a": "Until 10:30."},
        )

    async with owner_engine.begin() as conn:
        await conn.execute(text("DELETE FROM tenants WHERE id = :id"), {"id": tenant_id})

    async with owner_engine.connect() as conn:
        remaining = (
            await conn.execute(
                text("SELECT count(*) FROM faqs WHERE tenant_id = :t"), {"t": tenant_id}
            )
        ).scalar_one()
        properties = (
            await conn.execute(
                text("SELECT count(*) FROM properties WHERE tenant_id = :t"), {"t": tenant_id}
            )
        ).scalar_one()

    assert remaining == 0
    assert properties == 0
