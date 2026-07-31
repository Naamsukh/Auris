"""The database backstop, exercised without the application in the way.

`test_isolation.py` proves the handlers filter correctly. These tests prove the
database would hold the line anyway — they run deliberately unscoped queries, the
kind a future bug would produce, and assert that Postgres returns nothing rather
than everything.
"""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from backend.app.models import FAQ
from backend.app.tenancy import current_tenant_id, operator_session, tenant_session


@pytest.fixture
async def seeded(app_sessions, make_tenant, owner_engine):
    """Two hotels, each with one FAQ, inserted as the owner (bypassing RLS)."""

    async def seed(label: str):
        tenant_id, property_id = await make_tenant(name=f"{label} Hotel")
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO faqs (tenant_id, property_id, question, answer) "
                    "VALUES (:t, :p, :q, :a)"
                ),
                {"t": tenant_id, "p": property_id, "q": f"{label}?", "a": f"{label}!"},
            )
        return tenant_id, property_id

    return await seed("Alpha"), await seed("Beta")


async def test_a_query_with_no_tenant_set_reads_nothing(app_sessions, seeded):
    """Default deny: the failure mode is an empty result, never the whole table."""
    assert current_tenant_id.get() is None

    # A raw connection with no tenant in scope — what a forgotten context looks like.
    async with app_sessions.connect() as conn:
        count = (await conn.execute(text("SELECT count(*) FROM faqs"))).scalar_one()

    assert count == 0, "unscoped read returned rows — row-level security is not in force"


async def test_an_unfiltered_query_still_only_sees_one_tenant(seeded):
    """The whole point of the backstop.

    This query has no WHERE clause at all — exactly what a forgotten filter looks
    like — and it must still come back scoped.
    """
    (alpha_tenant, _), (beta_tenant, _) = seeded

    async with tenant_session(alpha_tenant) as session:
        rows = (await session.execute(select(FAQ))).scalars().all()

    assert [row.question for row in rows] == ["Alpha?"]
    assert all(row.tenant_id == alpha_tenant for row in rows)
    assert beta_tenant not in {row.tenant_id for row in rows}


async def test_each_tenant_sees_only_its_own_rows(seeded):
    (alpha_tenant, _), (beta_tenant, _) = seeded

    async with tenant_session(alpha_tenant) as session:
        alpha_rows = (await session.execute(select(FAQ))).scalars().all()
    async with tenant_session(beta_tenant) as session:
        beta_rows = (await session.execute(select(FAQ))).scalars().all()

    assert [r.question for r in alpha_rows] == ["Alpha?"]
    assert [r.question for r in beta_rows] == ["Beta?"]


async def test_writing_a_row_for_another_tenant_is_refused(seeded):
    """WITH CHECK: a mis-stamped insert must fail loudly, not land elsewhere."""
    (alpha_tenant, _), (beta_tenant, beta_property) = seeded

    with pytest.raises((DBAPIError, ProgrammingError)) as excinfo:
        async with tenant_session(alpha_tenant) as session:
            session.add(
                FAQ(
                    tenant_id=beta_tenant,
                    property_id=beta_property,
                    question="Planted?",
                    answer="Should never be stored.",
                )
            )
            await session.commit()

    assert "row-level security" in str(excinfo.value).lower()


async def test_updating_another_tenants_row_affects_nothing(seeded):
    """An UPDATE can't reach rows the policy hides, so it silently matches none."""
    (alpha_tenant, _), (beta_tenant, _) = seeded

    async with tenant_session(alpha_tenant) as session:
        result = await session.execute(
            text("UPDATE faqs SET answer = 'hijacked' WHERE tenant_id = :t"),
            {"t": beta_tenant},
        )
        await session.commit()
        assert result.rowcount == 0

    async with tenant_session(beta_tenant) as session:
        answers = (await session.execute(text("SELECT answer FROM faqs"))).scalars().all()
    assert answers == ["Beta!"]


async def test_deleting_another_tenants_row_affects_nothing(seeded):
    (alpha_tenant, _), (beta_tenant, _) = seeded

    async with tenant_session(alpha_tenant) as session:
        result = await session.execute(
            text("DELETE FROM faqs WHERE tenant_id = :t"), {"t": beta_tenant}
        )
        await session.commit()
        assert result.rowcount == 0


async def test_the_operator_role_can_see_across_tenants(seeded):
    """Install, routing, and token refresh depend on this — via a separate role.

    Asserts both hotels are visible from one session, not the exact table
    contents: the operator sees everything, including rows other tests left in
    the shared scratch database.
    """
    (alpha_tenant, _), (beta_tenant, _) = seeded

    async with operator_session() as session:
        visible = set(
            (
                await session.execute(
                    text("SELECT tenant_id FROM faqs WHERE tenant_id = ANY(:ids)"),
                    {"ids": [alpha_tenant, beta_tenant]},
                )
            ).scalars()
        )

    assert visible == {alpha_tenant, beta_tenant}


async def test_a_bogus_tenant_id_sees_nothing(seeded):
    async with tenant_session(uuid.uuid4()) as session:
        rows = (await session.execute(select(FAQ))).scalars().all()
    assert rows == []


async def test_the_tenant_stamp_does_not_leak_across_pooled_connections(app_sessions, seeded):
    """set_config(..., true) is transaction-local; prove it, because SET is not.

    A session-level SET would persist on a pooled connection and hand the next
    request the previous request's tenant — the worst possible failure here.
    """
    (alpha_tenant, _), _ = seeded

    async with tenant_session(alpha_tenant) as session:
        rows = (await session.execute(select(FAQ))).scalars().all()
        assert len(rows) == 1

    # Same pool, no tenant in scope now: the setting must be gone.
    async with app_sessions.connect() as conn:
        leaked = (
            await conn.execute(text("SELECT current_setting('app.tenant_id', true)"))
        ).scalar_one()
        count = (await conn.execute(text("SELECT count(*) FROM faqs"))).scalar_one()

    assert leaked in (None, ""), f"tenant stamp leaked across connections: {leaked!r}"
    assert count == 0


async def test_every_tenant_table_has_row_level_security_enabled(owner_engine):
    """A table added later without a policy would be a silent hole."""
    async with owner_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT relname, relrowsecurity FROM pg_class "
                    "WHERE relname = ANY(:tables) AND relkind = 'r'"
                ),
                {
                    "tables": [
                        "tenants",
                        "properties",
                        "faqs",
                        "bookings",
                        "calls",
                        "call_transcripts",
                        "chat_sessions",
                        "chat_messages",
                    ]
                },
            )
        ).all()

    unprotected = [name for name, enabled in rows if not enabled]
    assert not unprotected, f"tables without row-level security: {unprotected}"
