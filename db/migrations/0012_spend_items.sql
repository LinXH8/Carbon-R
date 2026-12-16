-- 0012: spend_items - an audit log of every spend description the app tried to categorise
--
-- The one judgement in spend-based Scope 3 is the model's choice of category; everything
-- after it is arithmetic. This table keeps that choice, with its confidence and reasoning,
-- so a person can review it and the eval can measure it later. One row per item the app
-- matched or put back to the user ("please categorise this item").
--
-- It is an audit log, not conversation memory: nothing reads it back into a chat. It is
-- keyed by `session_id` so it can be joined to persisted sessions if those are built.
-- Written only when the app calls the matching tool for a user; evals do not write here.
--
-- The factor is referenced, never copied: the value stays in `emission_factors`, and the
-- foreign key (null when the item was put back) ties a row to the exact factor row it used.
--
-- The money columns record how the amount became US dollars, so the figure can be
-- re-derived by hand: the amount and currency as given, the rate, the date the rate is for,
-- and where it came from.
--
-- Row-level security on and the API roles revoked, as in 0010 and 0011.
--
-- Idempotent: safe to re-run.

create table if not exists spend_items (
    id               bigserial   primary key,
    session_id       text        not null,
    created_at       timestamptz not null default now(),

    description      text        not null check (length(description) > 0),
    amount           numeric     check (amount >= 0),
    currency         text,
    spent_on         date,

    -- How the amount became US dollars (null if it was not converted).
    fx_rate          numeric,
    fx_rate_date     date,
    fx_provider      text,
    amount_usd       numeric     check (amount_usd >= 0),

    -- The outcome. 'matched' rows carry a category; 'needs_category' rows carry why not.
    status           text        not null check (status in ('matched', 'needs_category')),
    refusal_level    text        check (refusal_level in ('retrieval', 'declined', 'invalid', 'low')),
    chosen_category  text,
    category_unit    text,
    category_year    integer,
    confidence       numeric     check (confidence between 0 and 1),
    reasoning        text,
    candidates       jsonb,

    -- What produced the choice, so a later change of model or threshold is visible.
    embedding_model  text,
    judge_model      text,
    thresholds_frozen boolean,

    constraint spend_items_factor_fkey
        foreign key (chosen_category, category_unit, category_year)
        references emission_factors (category, unit, year),
    constraint spend_items_matched_has_category
        check (status <> 'matched' or chosen_category is not null)
);

create index if not exists spend_items_session_idx on spend_items (session_id, created_at);

comment on table spend_items is
    'Audit log of spend descriptions the app categorised: the model''s choice, confidence and '
    'reasoning, and how the amount became USD. Not conversation memory; holds no factor value.';

alter table spend_items enable row level security;

do $$
declare
    api_role text;
begin
    foreach api_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = api_role) then
            execute format('revoke all on public.spend_items from %I', api_role);
        end if;
    end loop;
end
$$;
