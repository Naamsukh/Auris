-- Runtime database roles, created once when the Postgres volume is initialized.
--
-- Neither role owns any table: the owner (POSTGRES_USER, `auris`) runs migrations,
-- and owners bypass their own tables' row-level security policies. Keeping the
-- app off the owner role is what makes RLS a real backstop rather than decoration.
--
--   auris_app      — the application. Constrained by tenant RLS policies.
--   auris_operator — cross-tenant work the app legitimately needs (OAuth install,
--                    inbound-number routing, token refresh). A separate role, not
--                    a session flag, so it can't be switched on from inside a query.
--
-- Passwords here are local-development defaults; real deployments create these
-- roles out of band with managed credentials.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auris_app') THEN
    CREATE ROLE auris_app LOGIN PASSWORD 'auris_app';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auris_operator') THEN
    CREATE ROLE auris_operator LOGIN PASSWORD 'auris_operator';
  END IF;
END $$;
