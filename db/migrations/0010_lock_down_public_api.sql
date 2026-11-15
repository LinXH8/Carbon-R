-- 0010: lock down the Supabase public API
--
-- Supabase exposes every table in `public` through PostgREST to the `anon` and
-- `authenticated` roles. These tables hold third-party text (GHG Protocol, peer reports:
-- "no licence", CC BY-NC-ND, "local use only") and the emission factors every figure is
-- traced to, and they were created with RLS off and full privileges granted to both roles.
-- Anyone holding the public anon key could read the text and rewrite a factor.
--
-- The backend never uses those roles: it connects with psycopg as `postgres`, which owns the
-- tables and bypasses RLS. So no policies are added. With RLS on and no policy, the API roles
-- see nothing even if a grant comes back; the REVOKE removes the grants as a second layer.
--
-- Guarded so it also runs on a plain Postgres (docker compose, CI), where `anon` and
-- `authenticated` do not exist: every loader replays all migrations on every run.
--
-- Idempotent: safe to re-run.

alter table emission_factors  enable row level security;
alter table sources           enable row level security;
alter table document_chunks   enable row level security;
alter table peer_disclosures  enable row level security;

-- A view runs with its owner's rights by default, which would let it read through the RLS
-- above for whoever may select from it. security_invoker makes it obey the caller's rights.
alter view peer_disclosures_verified set (security_invoker = true);

do $$
declare
    api_role text;
begin
    foreach api_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = api_role) then
            execute format(
                'revoke all on public.emission_factors, public.sources, public.document_chunks, '
                'public.peer_disclosures, public.peer_disclosures_verified from %I',
                api_role
            );
            -- Applies to tables the current role creates from now on. Supabase also sets
            -- defaults for supabase_admin, which this migration's role cannot change.
            execute format(
                'alter default privileges in schema public revoke all on tables from %I',
                api_role
            );
        end if;
    end loop;
end
$$;
