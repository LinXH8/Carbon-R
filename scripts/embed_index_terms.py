"""Embed the Census NAICS index terms for `suggest_factor_categories`. Idempotent and resumable.

    uv run python scripts/embed_index_terms.py --preview   no database, no embedding
    uv run python scripts/embed_index_terms.py             (or: make embed-index)

The 2017 NAICS Index File (US Census Bureau, `data/raw/2017_NAICS_Index_File.xlsx`, git-ignored)
lists about 20,000 everyday terms, each with the 2017 NAICS code it belongs to. The EPA factors
are filed under the same 2017 codes, so a term maps straight to an EPA category. Only terms whose
code is one of the EPA categories are kept; the rest are counted and reported, not hidden.

What is embedded is the TERM, never a factor value (CLAUDE.md rule 3): a term points at a category
and the value is fetched from `emission_factors` by exact SQL after a person has confirmed it.

Resumable: terms are embedded and committed in chunks, and a row whose stored text hash and model
already match is skipped, so a run that is interrupted (the database connection has dropped
mid-run before) is simply run again. Needs OPENAI_API_KEY and OPENAI_EMBEDDING_MODEL; the offline
tests cover the pure parts.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import load_epa_factors as epa
from carbon_r.config import PROJECT_ROOT
from carbon_r.db import DatabaseNotConfiguredError, apply_migrations, connect
from carbon_r.rag.embed import Embedder, configured_model, openai_embedder, to_pgvector
from carbon_r.rag.scoring import file_sha256
from carbon_r.xlsx import read_sheet

INDEX_PATH = PROJECT_ROOT / "data" / "raw" / "2017_NAICS_Index_File.xlsx"
SHEET = "2017NAICS"
HEADER = ("NAICS17", "INDEX ITEM DESCRIPTION")
CHUNK = 500

UPSERT = """
insert into factor_category_index_terms (
    category, unit, year, embedding_model, term, content_sha256, embedding
) values (%s, %s, %s, %s, %s, %s, %s::vector)
on conflict (category, unit, year, embedding_model, term) do update set
    content_sha256 = excluded.content_sha256,
    embedding      = excluded.embedding
"""


@dataclass(frozen=True)
class Item:
    category: str
    unit: str
    year: int
    term: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.term.encode("utf-8")).hexdigest()

    @property
    def key(self) -> tuple[str, str, int, str]:
        return (self.category, self.unit, self.year, self.term)


def terms_from_sheet(rows: dict[int, dict[str, str]]) -> list[tuple[str, str]]:
    """`(code, term)` for every data row of the index sheet. Pure.

    Cells are read by column letter, because a row omits its empty cells. The header is checked
    so a change in the publisher's layout fails loudly instead of embedding the wrong column.
    """
    first = rows[min(rows)]
    if (first.get("A1"), first.get("B1")) != HEADER:
        raise ValueError(f"Unexpected header in the index file: {first}")
    out = []
    for number in sorted(rows)[1:]:
        cells = rows[number]
        code, term = cells.get(f"A{number}", "").strip(), cells.get(f"B{number}", "").strip()
        if code and term:
            out.append((code, " ".join(term.split())))
    return out


def items(terms: Sequence[tuple[str, str]], known: dict[str, tuple[str, int]]) -> list[Item]:
    """The terms to embed: those whose code is an EPA category, one per (code, term). Pure.

    `known` maps a NAICS code to the (unit, year) of its EPA factor row. Terms differing only in
    case are one term.
    """
    seen: set[tuple[str, str]] = set()
    out: list[Item] = []
    for code, term in terms:
        if code not in known:
            continue
        marker = (code, term.casefold())
        if marker in seen:
            continue
        seen.add(marker)
        unit, year = known[code]
        out.append(Item(f"{epa.CATEGORY_PREFIX}{code}", unit, year, term))
    return out


def coverage(terms: Sequence[tuple[str, str]], kept: Sequence[Item]) -> dict[str, int]:
    """What the filter kept and dropped, for the report. Pure."""
    codes_in_file = {c for c, _ in terms}
    kept_codes = {i.category for i in kept}
    return {
        "terms_in_file": len(terms),
        "terms_kept": len(kept),
        "terms_dropped": len(terms) - len(kept),
        "codes_in_file": len(codes_in_file),
        "epa_categories_with_a_term": len(kept_codes),
    }


def plan(wanted: Sequence[Item], stored: dict[tuple[str, str, int, str], str]) -> list[Item]:
    """The items still to embed: new, or whose stored text hash differs. Pure."""
    return [i for i in wanted if stored.get(i.key) != i.sha256]


def load(path: Path = INDEX_PATH) -> tuple[list[tuple[str, str]], list[Item]]:
    terms = terms_from_sheet(read_sheet(path, SHEET))
    known = {r["naics"]: (r["unit"], epa.YEAR) for r in epa.read_literals()}
    return terms, items(terms, known)


def run(embed: Embedder | None = None) -> int:
    terms, wanted = load()
    try:
        model = configured_model()
        with connect() as conn:
            apply_migrations(conn)
            stored = {
                (c, u, y, t): h
                for c, u, y, t, h in conn.execute(
                    "select category, unit, year, term, content_sha256 "
                    "from factor_category_index_terms where embedding_model = %s",
                    (model,),
                )
            }
            todo = plan(wanted, stored)
            print(f"{len(wanted)} terms to hold, {len(stored)} already embedded with {model}")
            usage: list[dict] = []
            embed = embed or openai_embedder(model, usage)
            for start in range(0, len(todo), CHUNK):
                chunk = todo[start : start + CHUNK]
                vectors = embed([i.term for i in chunk])
                with conn.cursor() as cur:
                    cur.executemany(
                        UPSERT,
                        [
                            (i.category, i.unit, i.year, model, i.term, i.sha256, to_pgvector(v))
                            for i, v in zip(chunk, vectors, strict=True)
                        ],
                    )
                conn.commit()
                print(f"  embedded {min(start + CHUNK, len(todo))} of {len(todo)}", flush=True)
            tokens = sum(u.get("total_tokens", 0) for u in usage)
            print(f"embedded {len(todo)} terms, {tokens} tokens" if todo else "nothing to embed")
    except DatabaseNotConfiguredError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


def preview() -> int:
    terms, wanted = load()
    report = coverage(terms, wanted)
    print(f"index file sha256 {file_sha256(INDEX_PATH)}")
    for name, value in report.items():
        print(f"  {name}: {value}")
    print("first five terms to embed:")
    for item in wanted[:5]:
        print(f"  {item.category}  {item.term!r}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="print, embed nothing")
    args = parser.parse_args()
    return preview() if args.preview else run()


if __name__ == "__main__":
    raise SystemExit(main())
