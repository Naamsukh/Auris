"""Row-level security: the database refuses cross-tenant rows on its own.

The application already filters every query by tenant. This is the backstop for
the day someone forgets — a new endpoint, a `db.get()` that slips through review,
a hand-written query. Without it, one missing WHERE clause is a data breach; with
it, the same mistake returns nothing.

Two design choices worth stating, because both are easy to get wrong:

**Default deny.** The policy compares `tenant_id` against `app.tenant_id`, read
with `current_setting(..., true)` so an unset variable yields NULL rather than
erroring. NULL makes the comparison NULL, which is not true, so a query with no
tenant set reads *zero* rows. The failure mode is an empty result, never a full
table. `WITH CHECK` applies the same test to writes, so a mis-stamped insert is a
hard error instead of a row filed under the wrong hotel.

**Roles, not a session flag.** Cross-tenant work runs as `auris_operator`, which
has its own permissive policy. The alternative — a `bypass` variable the app can
set — would mean any SQL-execution foothold could switch isolation off for itself.
Getting operator access requires different database credentials.

`FORCE ROW LEVEL SECURITY` is deliberately not used: the app never connects as the
table owner (`assert_app_role()` refuses to boot otherwise), the owner is a
superuser in local development so FORCE would change nothing there, and on managed
Postgres it would subject owner-run data migrations to these policies.

Revision ID: 0003_rls
Revises: 0002_tenancy
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_rls"
down_revision: str | None = "0002_tenancy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "auris_app"
OPERATOR_ROLE = "auris_operator"

# The column naming each table's owning tenant. `tenants` is itself keyed by id.
TENANT_TABLES: dict[str, str] = {
    "tenants": "id",
    "properties": "tenant_id",
    "faqs": "tenant_id",
    "bookings": "tenant_id",
    "calls": "tenant_id",
    "call_transcripts": "tenant_id",
    "chat_sessions": "tenant_id",
    "chat_messages": "tenant_id",
}


def _role_exists(role: str) -> str:
    return f"SELECT FROM pg_roles WHERE rolname = '{role}'"


def upgrade() -> None:
    for table, column in TENANT_TABLES.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

        # NULLIF turns the empty string the app writes when no tenant is in scope
        # into NULL, so "no tenant" and "unset" behave identically: deny.
        predicate = f"{column} = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
        # Dollar-quoted so the predicate's own single quotes survive being nested
        # inside EXECUTE.
        op.execute(
            f"""
            DO $outer$
            BEGIN
              IF EXISTS ({_role_exists(APP_ROLE)}) THEN
                EXECUTE $ddl$CREATE POLICY tenant_isolation ON {table}
                             FOR ALL TO {APP_ROLE}
                             USING ({predicate})
                             WITH CHECK ({predicate})$ddl$;
              END IF;
              IF EXISTS ({_role_exists(OPERATOR_ROLE)}) THEN
                EXECUTE $ddl$CREATE POLICY operator_all ON {table}
                             FOR ALL TO {OPERATOR_ROLE}
                             USING (true) WITH CHECK (true)$ddl$;
              END IF;
            END $outer$;
            """
        )


def downgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"DROP POLICY IF EXISTS operator_all ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
