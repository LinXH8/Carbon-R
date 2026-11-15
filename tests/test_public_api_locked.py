"""The Supabase public API stays shut (migration 0010).

PostgREST serves every table in `public` to `anon` and `authenticated`. The tables hold
third-party source text and the emission factors, and the backend reaches them as `postgres`,
so no API role should be able to see or change any of it. This runs against the real
database and skips without DATABASE_URL, like the other database-backed tests; a table added
later without RLS fails here rather than going public unnoticed.
"""

from __future__ import annotations

import pytest

from carbon_r.config import get_settings

pytestmark = pytest.mark.skipif(
    not get_settings().database_configured, reason="DATABASE_URL not configured"
)

API_ROLES = ("anon", "authenticated")


def _query(sql: str, params: tuple = ()) -> list[tuple]:
    from carbon_r.db import connect

    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def test_every_public_table_has_row_level_security():
    rows = _query(
        """
        select c.relname
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relrowsecurity
        order by 1
        """
    )
    assert [r[0] for r in rows] == [], "tables in public with RLS disabled"


def test_every_public_view_runs_with_the_callers_rights():
    """A view cannot have RLS; a security-definer view reads through it as its owner."""
    rows = _query(
        """
        select c.relname
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind in ('v', 'm')
          and not coalesce('security_invoker=true' = any (c.reloptions), false)
        order by 1
        """
    )
    assert [r[0] for r in rows] == [], "views in public that are not security_invoker"


def test_the_api_roles_hold_no_privilege_on_anything_in_public():
    rows = _query(
        """
        select grantee, table_name, privilege_type
        from information_schema.role_table_grants
        where table_schema = 'public' and grantee = any (%s)
        order by 1, 2, 3
        """,
        (list(API_ROLES),),
    )
    assert rows == [], "grants to anon / authenticated in public"
