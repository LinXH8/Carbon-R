-- 0015: spend_items - the uploaded document a spend row was read from
--
-- A purchase ledger's rows reach `match_spend_item` one at a time, and the log kept the
-- category choice but not the ledger the row came from, so a reviewer could not find the
-- row in its source. The filename is stored with the id because a document id only means
-- something inside one session and the uploaded file is not kept.
--
-- Both are null for a spend the user typed in the chat, which has no document, and for rows
-- logged before this migration. There is no foreign key: uploaded documents are not stored
-- in the database.
--
-- Idempotent: safe to re-run.

alter table spend_items add column if not exists document_id   text;
alter table spend_items add column if not exists document_name text;

comment on column spend_items.document_id is
    'The session''s id for the purchase ledger this row was read from; null if typed in the chat.';
comment on column spend_items.document_name is
    'That ledger''s filename, kept because the id is only meaningful within one session.';
