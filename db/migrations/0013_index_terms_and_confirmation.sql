-- 0013: category index terms, and the audit log's suggest-and-confirm statuses
--
-- Two changes, one for each half of the redesigned spend matching (docs/blocks/TIER3_BLOCK2.md,
-- "Redesign: suggest, ask, confirm").
--
-- 1. factor_category_index_terms: the US Census NAICS index maps about 20,000 plain-language
--    terms ("ketchup", "chopsticks") to NAICS codes. Embedding the terms next to the category
--    titles lets a description reach a category whose title shares no words with it. As with
--    factor_category_embeddings (0011), what is embedded is a NAME, never a factor: the foreign
--    key points at emission_factors and the value is read from there by exact SQL after the user
--    has confirmed a category (CLAUDE.md rule 3). Only terms whose code is an EPA category are
--    loaded, so every row has a factor row to point at.
--
-- 2. spend_items: the matcher no longer decides a category alone. A row can now record that
--    categories were SUGGESTED and are awaiting a person, or that a person CONFIRMED one. The
--    statuses 'matched' and 'needs_category' stay valid so rows written before this change are
--    still legal.
--
-- Row-level security on and the API roles revoked, as in 0010 to 0012.
--
-- Idempotent: safe to re-run.

create table if not exists factor_category_index_terms (
    id              bigserial   primary key,
    category        text        not null,
    unit            text        not null,
    year            integer     not null,
    embedding_model text        not null,
    term            text        not null check (length(term) > 0),
    content_sha256  text        not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
    embedding       vector(1536) not null,

    constraint factor_category_index_terms_key unique (category, unit, year, embedding_model, term),
    constraint factor_category_index_terms_factor_fkey
        foreign key (category, unit, year) references emission_factors (category, unit, year)
        on delete cascade
);

create index if not exists factor_category_index_terms_model_idx
    on factor_category_index_terms (embedding_model);

comment on table factor_category_index_terms is
    'Census NAICS index terms embedded for category suggestion. Holds no factor value: the value '
    'is read from emission_factors by exact SQL once a person has confirmed a category.';

alter table factor_category_index_terms enable row level security;

alter table spend_items drop constraint if exists spend_items_status_check;
alter table spend_items
    add constraint spend_items_status_check
    check (status in ('matched', 'needs_category', 'suggested', 'confirmed'));

alter table spend_items drop constraint if exists spend_items_matched_has_category;
alter table spend_items
    add constraint spend_items_matched_has_category
    check (status not in ('matched', 'confirmed') or chosen_category is not null);

alter table spend_items add column if not exists suggestions   jsonb;
alter table spend_items add column if not exists needs_to_know text;

comment on column spend_items.suggestions is
    'The ranked categories shown to the user (category, title, reason), for status suggested.';
comment on column spend_items.needs_to_know is
    'The one fact the matcher said would settle an ambiguous or vague description.';

do $$
declare
    api_role text;
begin
    foreach api_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = api_role) then
            execute format(
                'revoke all on public.factor_category_index_terms from %I', api_role
            );
        end if;
    end loop;
end
$$;
