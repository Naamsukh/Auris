"""The migration baseline and the role split it depends on.

These are the invariants the whole tenancy design rests on: the schema comes from
Alembic, the app role can read and write data, and the app role cannot change
schema. If the last one ever fails, the app is running as an owner and every
row-level security policy added later is silently inert.
"""

import pytest
from sqlalchemy import text


async def test_migrations_create_every_table(owner_engine):
    async with owner_engine.connect() as conn:
        tables = set(
            (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            )
            .scalars()
            .all()
        )

    assert {
        "faqs",
        "bookings",
        "calls",
        "call_transcripts",
        "chat_sessions",
        "chat_messages",
    } <= tables


async def test_pgvector_extension_installed(owner_engine):
    async with owner_engine.connect() as conn:
        installed = (
            await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
        ).scalar()
    assert installed == 1


async def test_no_hnsw_index_on_faqs(owner_engine):
    """Dropped deliberately: HNSW post-filters tenant scoping and can hide rows."""
    async with owner_engine.connect() as conn:
        indexes = (
            (await conn.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'faqs'")))
            .scalars()
            .all()
        )
    assert not any("hnsw" in name for name in indexes)


async def test_app_role_can_read_and_write(app_sessions, make_tenant):
    """The app role has the DML it needs — inside a tenant scope.

    Scope is not incidental to this test: once row-level security is enabled, a
    write with no tenant in context is refused, which is the intended behaviour.
    """
    from backend.app.tenancy import current_tenant_id

    tenant_id, property_id = await make_tenant()
    token = current_tenant_id.set(tenant_id)

    try:
        async with app_sessions.begin() as conn:
            faq_id = (
                await conn.execute(
                    text(
                        "INSERT INTO faqs (tenant_id, property_id, question, answer) "
                        "VALUES (:t, :p, :q, :a) RETURNING id"
                    ),
                    {
                        "t": tenant_id,
                        "p": property_id,
                        "q": "Is check-in flexible?",
                        "a": "Early check-in depends on availability.",
                    },
                )
            ).scalar_one()

            answer = (
                await conn.execute(text("SELECT answer FROM faqs WHERE id = :id"), {"id": faq_id})
            ).scalar_one()
            assert answer == "Early check-in depends on availability."

            await conn.execute(text("DELETE FROM faqs WHERE id = :id"), {"id": faq_id})
    finally:
        current_tenant_id.reset(token)


async def test_app_role_cannot_change_schema(app_engine):
    """The app must not be able to run DDL — that is the owner's job, via Alembic."""
    from sqlalchemy.exc import ProgrammingError  # noqa: PLC0415

    with pytest.raises(ProgrammingError, match="must be owner|permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text("ALTER TABLE faqs ADD COLUMN smuggled TEXT"))


async def test_app_role_is_not_superuser_or_bypassrls(app_engine):
    """assert_app_role()'s invariant, checked directly against the test role."""
    async with app_engine.connect() as conn:
        unconstrained = (
            await conn.execute(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).scalar_one()
    assert unconstrained is False


async def test_operator_role_can_read_and_write(operator_engine, make_tenant):
    """The operator role exists and has DML, so cross-tenant paths work later."""
    tenant_id, property_id = await make_tenant()

    async with operator_engine.begin() as conn:
        faq_id = (
            await conn.execute(
                text(
                    "INSERT INTO faqs (tenant_id, property_id, question, answer) "
                    "VALUES (:t, :p, :q, :a) RETURNING id"
                ),
                {
                    "t": tenant_id,
                    "p": property_id,
                    "q": "Do you have parking?",
                    "a": "Yes, on-site.",
                },
            )
        ).scalar_one()
        await conn.execute(text("DELETE FROM faqs WHERE id = :id"), {"id": faq_id})


# ----- boot-time configuration checks -----


def _settings(**overrides):
    """Settings for a non-local deployment, with everything valid unless overridden."""
    from backend.app.config import Settings

    valid = {
        "app_env": "dev",
        "app_base_url": "https://calls.example",
        "session_jwt_secret": "s" * 40,
        "operator_api_key": "o" * 40,
        "internal_api_key": "i" * 40,
        "apaleo_client_id": "client-1",
        "apaleo_client_secret": "secret-value",
        "token_encryption_key": "a-fernet-key",
        "operator_database_url": "postgresql+asyncpg://auris_operator:x@db/auris",
        "_env_file": None,
    }
    return Settings(**{**valid, **overrides})


def test_a_valid_deployment_boots():
    _settings().require_production_secrets()


def test_local_development_is_exempt():
    """Otherwise nobody could run the app without provisioning every secret."""
    from backend.app.config import Settings

    Settings(app_env="local", _env_file=None).require_production_secrets()


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"session_jwt_secret": ""}, "SESSION_JWT_SECRET"),
        ({"session_jwt_secret": "tooshort"}, "SESSION_JWT_SECRET"),
        ({"operator_api_key": ""}, "OPERATOR_API_KEY"),
        ({"internal_api_key": ""}, "INTERNAL_API_KEY"),
        ({"apaleo_client_secret": ""}, "APALEO_CLIENT_SECRET"),
        ({"apaleo_client_id": ""}, "APALEO_CLIENT_ID"),
        ({"token_encryption_key": ""}, "TOKEN_ENCRYPTION_KEY"),
        # Falling back to the app role would make every cross-tenant read empty.
        ({"operator_database_url": ""}, "OPERATOR_DATABASE_URL"),
        # Provider signatures are verified against this, so http would be a lie.
        ({"app_base_url": "http://calls.example"}, "APP_BASE_URL"),
    ],
)
def test_an_insecure_deployment_refuses_to_boot(override, expected):
    with pytest.raises(RuntimeError, match=expected):
        _settings(**override).require_production_secrets()
