"""Embed the EPA category names for `match_factor_category`. Idempotent: safe to re-run.

    uv run python scripts/embed_factor_categories.py --preview   no database, no embedding
    uv run python scripts/embed_factor_categories.py             (or: make embed-epa)

Only the category NAME (the NAICS title) is embedded, never a factor value (CLAUDE.md
rule 3). A row is left alone when its stored text hash and model already match, so a second
run embeds nothing; a changed title or a changed model re-embeds just that row.

Needs OPENAI_API_KEY and OPENAI_EMBEDDING_MODEL, so it runs locally and not in CI. The
offline tests cover `plan`, which is pure.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from dataclasses import dataclass

import load_epa_factors as epa
from carbon_r.db import DatabaseNotConfiguredError, apply_migrations, connect
from carbon_r.rag.embed import Embedder, configured_model, openai_embedder, to_pgvector

UPSERT = """
insert into factor_category_embeddings (
    category, unit, year, embedding_model, text, content_sha256, embedding
) values (%s, %s, %s, %s, %s, %s, %s::vector)
on conflict (category, unit, year, embedding_model) do update set
    text           = excluded.text,
    content_sha256 = excluded.content_sha256,
    embedding      = excluded.embedding
"""


@dataclass(frozen=True)
class Item:
    category: str
    unit: str
    year: int
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def items() -> list[Item]:
    """One item per EPA category: the NAICS title is the text that gets embedded."""
    return [
        Item(
            category=f"{epa.CATEGORY_PREFIX}{record['naics']}",
            unit=record["unit"],
            year=epa.YEAR,
            text=record["title"],
        )
        for record in epa.read_literals()
    ]


def plan(wanted: Sequence[Item], stored: dict[tuple[str, str, int], str]) -> list[Item]:
    """The items that still need embedding: new, or whose stored text hash differs. Pure."""
    return [i for i in wanted if stored.get((i.category, i.unit, i.year)) != i.sha256]


def run(embed: Embedder | None = None) -> int:
    wanted = items()
    try:
        model = configured_model()
        with connect() as conn:
            apply_migrations(conn)
            stored = {
                (c, u, y): h
                for c, u, y, h in conn.execute(
                    "select category, unit, year, content_sha256 "
                    "from factor_category_embeddings where embedding_model = %s",
                    (model,),
                )
            }
            todo = plan(wanted, stored)
            print(f"{len(wanted)} categories, {len(stored)} already embedded with {model}")
            if todo:
                usage: list[dict] = []
                embed = embed or openai_embedder(model, usage)
                vectors = embed([i.text for i in todo])
                for item, vector in zip(todo, vectors, strict=True):
                    conn.execute(
                        UPSERT,
                        (
                            item.category,
                            item.unit,
                            item.year,
                            model,
                            item.text,
                            item.sha256,
                            to_pgvector(vector),
                        ),
                    )
                tokens = sum(u.get("total_tokens", 0) for u in usage)
                print(f"embedded {len(todo)}, {tokens} tokens")
            else:
                print("nothing to embed")
    except DatabaseNotConfiguredError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


def preview() -> int:
    wanted = items()
    print(f"{len(wanted)} categories; first five texts to embed:")
    for item in wanted[:5]:
        print(f"  {item.category}  {item.text!r}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="print, embed nothing")
    args = parser.parse_args()
    return preview() if args.preview else run()


if __name__ == "__main__":
    raise SystemExit(main())
