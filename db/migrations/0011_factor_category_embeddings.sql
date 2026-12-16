-- 0011: factor_category_embeddings - what a spend description is matched against
--
-- Rule 3 in CLAUDE.md: a factor VALUE is never retrieved by embedding distance. Similarity
-- search is allowed for one other job: matching a spend description to a factor CATEGORY
-- (`match_factor_category`), after which exact SQL fetches the value. This table is that
-- second job's index, and it is deliberately not `document_chunks`, which holds prose only
-- (its corpus check allows 'methodology' and 'peer', and its comment says it never holds
-- anything factor-shaped).
--
-- What is embedded is the category's NAME (for the EPA rows, the NAICS title), never the
-- factor. This table holds no factor value: the foreign key points at `emission_factors`,
-- and the value is read from there by (category, unit, year) once a category is chosen.
--
-- `embedding_model` travels with every vector, as in `document_chunks`: vectors from two
-- models are not comparable, and every search filters on it.
-- `content_sha256` is the hash of the embedded text, so a re-run can tell an unchanged row
-- from one whose title changed without re-embedding anything.
--
-- No approximate index: about a thousand rows, so an exact scan is instant and the eval
-- stays reproducible, as ADR 0002 records for `document_chunks`.
--
-- Row-level security on and the API roles revoked, as 0010 does for every other table.
--
-- Idempotent: safe to re-run.

create table if not exists factor_category_embeddings (
    id              bigserial   primary key,
    category        text        not null,
    unit            text        not null,
    year            integer     not null,
    embedding_model text        not null,
    text            text        not null check (length(text) > 0),
    content_sha256  text        not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
    embedding       vector(1536) not null,

    constraint factor_category_embeddings_key unique (category, unit, year, embedding_model),
    constraint factor_category_embeddings_factor_fkey
        foreign key (category, unit, year) references emission_factors (category, unit, year)
        on delete cascade
);

create index if not exists factor_category_embeddings_model_idx
    on factor_category_embeddings (embedding_model);

comment on table factor_category_embeddings is
    'Category names embedded for match_factor_category. Holds no factor value: the value is '
    'read from emission_factors by exact SQL once a category is chosen (CLAUDE.md rule 3).';

alter table factor_category_embeddings enable row level security;

do $$
declare
    api_role text;
begin
    foreach api_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = api_role) then
            execute format('revoke all on public.factor_category_embeddings from %I', api_role);
        end if;
    end loop;
end
$$;
