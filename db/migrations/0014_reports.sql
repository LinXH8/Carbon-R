-- 0014: reports and report_items - a saved, line-by-line record of a supplier emissions report
--
-- Until now a calculation lived only in the session's memory and was gone with it. A report
-- is written when the user asks for one: one `reports` row for the document as a whole, and
-- one `report_items` row per calculation line in it (many items to one report).
--
-- Each item is a SNAPSHOT of the line as it was computed: the figure, the derivation, the
-- activity it came from, the source document and page, and the factor with its publisher and
-- year. The snapshot is what lets a figure be re-derived by hand after the session is gone.
-- The factor is also referenced by a foreign key to `emission_factors` (null for none), so a
-- row ties to the exact factor row it used; the snapshot keeps what the user was shown.
--
-- Totals are not stored as independent facts: `total_kg_co2e` on a report is the sum of its
-- items, computed in Python when the report is built (rule 1).
--
-- It is an audit record, not conversation memory: nothing reads it back into a chat, and the
-- app has no user accounts, so there is no "my reports" lookup. `session_id` says where it
-- came from.
--
-- Row-level security on and the API roles revoked, as in 0010 to 0012.
--
-- Idempotent: safe to re-run.

create table if not exists reports (
    id               bigserial   primary key,
    session_id       text        not null,
    created_at       timestamptz not null default now(),

    company_name     text,
    period_start     date,
    period_end       date,
    total_kg_co2e    numeric     not null check (total_kg_co2e >= 0),
    kg_co2e_by_scope jsonb       not null,
    -- What the report must say about itself (estimated readings, not assured, ...).
    disclosures      jsonb       not null default '{}'::jsonb,
    -- Carbon-tax threshold note, when one was made; the figures it used travel with it.
    tax_note         jsonb
);

create index if not exists reports_session_idx on reports (session_id, created_at);

create table if not exists report_items (
    id               bigserial   primary key,
    report_id        bigint      not null references reports (id) on delete cascade,
    line_no          integer     not null check (line_no >= 1),

    scope            integer     not null check (scope between 1 and 3),
    method           text,
    kg_co2e          numeric     not null check (kg_co2e >= 0),
    kg_co2e_exact    numeric     not null check (kg_co2e_exact >= 0),
    derivation       text        not null,

    -- Where the quantity came from.
    calculation_ref  text        not null,
    document_id      text,
    document_name    text,
    source_page      integer     check (source_page >= 1),
    activity         jsonb       not null,

    -- The factor, as shown to the user (rule 2), and the row it points at.
    factor           jsonb       not null,
    factor_category  text,
    factor_unit      text,
    factor_year      integer,
    spend_item_id    bigint      references spend_items (id),

    constraint report_items_line_unique unique (report_id, line_no),
    constraint report_items_factor_fkey
        foreign key (factor_category, factor_unit, factor_year)
        references emission_factors (category, unit, year)
);

comment on table reports is
    'A saved supplier emissions report: totals computed in Python from its report_items. '
    'An audit record; the app has no accounts, so it is not reopened by user.';
comment on table report_items is
    'One calculation line of a report, snapshotted with its inputs, source document and page, '
    'and the factor with publisher and year, so the figure can be re-derived by hand.';

alter table reports enable row level security;
alter table report_items enable row level security;

do $$
declare
    api_role text;
    tbl text;
begin
    foreach api_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = api_role) then
            foreach tbl in array array['reports', 'report_items'] loop
                execute format('revoke all on public.%I from %I', tbl, api_role);
            end loop;
        end if;
    end loop;
end
$$;
