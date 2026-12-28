"""`suggest_factor_categories` and `confirm_factor_category` - a spend description to a category,
decided by a PERSON.

This replaces `factor_match.match_factor_category` for the agent. That tool let a judging model
choose a category alone, gated by the model's own confidence. On 81 held-out items the gate
failed: every one of the 8 bad matches carried confidence 0.91 to 0.98
(docs/blocks/TIER3_BLOCK2.md).
So the model no longer decides. It SUGGESTS, and a person confirms before any figure exists:

    embed the description -> the TOP_K categories by best-matching title or Census index term
    -> a judging model ranks up to three of them and, where the description does not settle it,
       says the one fact that would
    -> Python checks every suggestion is one of the candidates it was shown
    -> the user is shown the suggestions and confirms one          (this module returns here)
    -> `confirm_factor_category` accepts the user's choice ONLY if it was among the candidates
       offered for that description, and exact SQL fetches the factor for it.

The factor VALUE never comes from the embedding or the judge (CLAUDE.md rule 3): it is fetched by
`(category, unit, year)`, with its full provenance, once a person has confirmed the category.
The module never returns a factor for an unconfirmed item, so a figure with no human choice
behind it cannot be built from it.

Why the retrieval changed: the search scores a category by its best-matching TITLE or CENSUS INDEX
TERM, and reports which term matched. The index says "ketchup" belongs to fruit and vegetable
canning; the title alone shares no word with it. The index is a primary source read and recorded
in docs/SOURCES.md. The author's own labels for some items came from that same index, so results
are reported for items labelled from it and items labelled without it separately.

`SUGGESTION_DESIGN_FROZEN` is False until the design is frozen on the development items. The final
held-out set refuses to run before then.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from typing import Any

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from carbon_r.config import get_settings
from carbon_r.db import DatabaseNotConfiguredError, connect
from carbon_r.rag.embed import EmbeddingNotConfiguredError, configured_model, to_pgvector
from carbon_r.tools.base import ToolResult, error, no_results, ok
from carbon_r.tools.factors import lookup_emission_factor
from carbon_r.tracing import generation_name

TOP_K = 10
SUGGESTIONS_SHOWN = 5
SUGGESTION_DESIGN_FROZEN = True

# The EPA rows are published for 2022 and in one unit string; the same constants the previous
# matcher used, restated here so this module does not depend on the one it replaces.
EPA_FACTOR_YEAR = 2022
EPA_UNIT = "kg CO2e/2022 USD, purchaser price"


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    category: str
    title: str
    unit: str
    year: int
    similarity: float
    # The Census index term that matched best, when a term beat the title; else None.
    matched_term: str | None = None


class Suggestion(BaseModel):
    """One category the judge proposes, with its reason."""

    model_config = ConfigDict(extra="forbid")

    category: str = Field(description="The category id of exactly one candidate")
    reason: str = Field(description="One short sentence: why this category fits the purchase")


class CategoryRanking(BaseModel):
    """What the judging model returns. Its suggestions are checked, never believed.

    Field order is the order the model writes them in, so the reasoning comes first."""

    model_config = ConfigDict(extra="forbid")

    reasoning: str = Field(
        description="One or two sentences on what the purchase is and which candidates fit"
    )
    suggestions: list[Suggestion] = Field(
        description="Up to five candidates that could fit, best first. Empty if none fit"
    )
    needs_to_know: str | None = Field(
        description=(
            "Set this when the description does not settle the category: the ONE fact that "
            "would choose between the plausible candidates, phrased as a question to the "
            "buyer (for example 'Is it a commercial range or a household one?'), or what is "
            "missing if the description is too vague to categorise. Null only when the "
            "description clearly identifies one candidate"
        )
    )


JUDGE_INSTRUCTION = """\
You are helping a person categorise a purchase so that an emission factor for its category can \
be looked up afterwards. You do not know or choose any emission factor, and you do not make the \
final choice: the person confirms.

Rules:
- Suggest from the candidates below only. Never invent or edit a category id.
- Rank up to five candidates that could fit, best first. Fewer is fine; none is fine.
- If the description does not settle which candidate applies, set needs_to_know to the one \
fact that would (for example commercial or household, bought-in or made on site, which kind). \
Do the same when it is too vague to categorise ("supplies", "miscellaneous"): say what is missing.
- Set needs_to_know to null only when the description clearly identifies one candidate.
- Each candidate shows the Census index term that matched, when there was one. A term is \
evidence of where the industry classifies the product, not proof that this purchase is it.
- Write the reasoning first, then the suggestions, then needs_to_know.

Purchase: {description}

Candidates:
{candidates}
"""


def judge_fingerprint() -> str:
    """The instruction and the output schema. Evals put it in their cache keys so a changed
    prompt or schema never reuses an old judgement."""
    schema = json.dumps(CategoryRanking.model_json_schema())
    return hashlib.sha256(f"{JUDGE_INSTRUCTION}\x1f{schema}".encode()).hexdigest()[:16]


Fetcher = Callable[[list[float], int], list[dict[str, Any]]]
Ranker = Callable[[str, Sequence[Candidate]], CategoryRanking]
Lookup = Callable[[str, str, int], ToolResult]

# A category is scored by whichever of its title or index terms is nearest the description. The
# title row is always present; the terms table may be empty (then this is the title-only search).
_SEARCH_SQL = """
with hits as (
    select category, unit, year, text as matched_text, 'title' as kind,
           1 - (embedding <=> %(query)s::vector) as similarity
    from factor_category_embeddings
    where embedding_model = %(embedding_model)s
    union all
    select category, unit, year, term, 'term',
           1 - (embedding <=> %(query)s::vector)
    from factor_category_index_terms
    where embedding_model = %(embedding_model)s
),
best as (
    select distinct on (category, unit, year)
           category, unit, year, matched_text, kind, similarity
    from hits
    order by category, unit, year, similarity desc
)
select b.category, t.text as title, b.unit, b.year, b.similarity,
       case when b.kind = 'term' then b.matched_text end as matched_term
from best b
join factor_category_embeddings t
  on t.category = b.category and t.unit = b.unit and t.year = b.year
 and t.embedding_model = %(embedding_model)s
order by b.similarity desc, b.category
limit %(k)s
"""


def _db_fetch(vector: list[float], k: int) -> list[dict[str, Any]]:
    params = {"query": to_pgvector(vector), "embedding_model": configured_model(), "k": k}
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(_SEARCH_SQL, params).fetchall()


def retrieve(
    description: str,
    *,
    k: int = TOP_K,
    embed: Callable[[Sequence[str]], list[list[float]]] | None = None,
    fetch: Fetcher | None = None,
) -> list[Candidate]:
    """The ranked candidates by best title-or-term similarity. No floor, no judge."""
    if embed is None:
        from carbon_r.rag.embed import openai_embedder

        embed = openai_embedder()
    (vector,) = embed([description])
    return [Candidate(**row) for row in (fetch or _db_fetch)(vector, k)]


def openai_ranker(usage: list[dict] | None = None) -> Ranker:
    from carbon_r.llm import openai_client

    settings = get_settings()
    client = openai_client()

    def rank(description: str, candidates: Sequence[Candidate]) -> CategoryRanking:
        listing = "\n".join(_describe(c) for c in candidates)
        response = client.responses.parse(
            model=settings.openai_model,
            input=JUDGE_INSTRUCTION.format(description=description, candidates=listing),
            text_format=CategoryRanking,
            **generation_name("rank-categories"),
        )
        if usage is not None and getattr(response, "usage", None) is not None:
            usage.append(response.usage.model_dump())
        if response.output_parsed is None:
            raise RuntimeError(f"Ranker returned no parsed output (status {response.status!r})")
        return response.output_parsed

    return rank


def _describe(candidate: Candidate) -> str:
    line = f"- {candidate.category}: {candidate.title}"
    if candidate.matched_term:
        line += f' (Census index term matched: "{candidate.matched_term}")'
    return line


ASK_MESSAGE = (
    "Do not choose a category for the user and do not calculate this item until they have "
    "confirmed one. Show them the suggestions below, put the question to them if there is one, "
    "and wait for their answer."
)


def _suggest(
    description: str, candidates: Sequence[Candidate], ranking: CategoryRanking | None
) -> ToolResult:
    """The whole decision, with no database, model or network. Pure.

    Returns the suggestions to put to the user. It never returns a factor and never `ok`: an
    item is not categorised until `confirm_factor_category` has accepted a person's choice.
    """
    base: dict[str, Any] = {"description": description, "awaiting_confirmation": True}
    if not candidates:
        return no_results(
            "No factor categories are loaded for this embedding model, so nothing can be "
            "suggested. Run scripts/embed_factor_categories.py. " + ASK_MESSAGE,
            base | {"suggestions": [], "needs_to_know": None, "candidates": []},
        )
    if ranking is None:
        raise ValueError("A ranking is required when there are candidates.")

    by_category = {c.category: c for c in candidates}
    suggestions: list[dict[str, Any]] = []
    for suggestion in ranking.suggestions:
        candidate = by_category.get(suggestion.category)
        if candidate is None or any(s["category"] == candidate.category for s in suggestions):
            continue  # an invented category, or a repeat: never shown
        suggestions.append(
            {
                "category": candidate.category,
                "title": candidate.title,
                "matched_term": candidate.matched_term,
                "similarity": round(candidate.similarity, 4),
                "reason": suggestion.reason,
            }
        )
        if len(suggestions) == SUGGESTIONS_SHOWN:
            break

    shown = {s["category"] for s in suggestions}
    needs = (ranking.needs_to_know or "").strip() or None
    # A default is pre-selected only when the judge found the description unambiguous.
    default = suggestions[0]["category"] if suggestions and needs is None else None
    data = base | {
        "suggestions": suggestions,
        "default": default,
        "needs_to_know": needs,
        "other_candidates": [
            {"category": c.category, "title": c.title, "matched_term": c.matched_term}
            for c in candidates
            if c.category not in shown
        ],
        "judge_reasoning": ranking.reasoning,
        "candidates": [
            c.model_dump(mode="json") | {"similarity": round(c.similarity, 4)} for c in candidates
        ],
    }

    if not suggestions:
        question = f" What is missing: {needs}" if needs else ""
        return no_results(
            f"Please categorise this item: no candidate fits '{description}'.{question} "
            + ASK_MESSAGE,
            data,
        )

    lines = [
        f"{i}. {s['title']} [{s['category']}]"
        + (f' (matched Census index term "{s["matched_term"]}")' if s["matched_term"] else "")
        + f" - {s['reason']}"
        for i, s in enumerate(suggestions, start=1)
    ]
    question = f" Question for the user: {needs}" if needs else ""
    pre = (
        f" Suggested default: {suggestions[0]['title']}."
        if default
        else " No default is suggested: the description does not settle it."
    )
    return no_results(
        f"Suggested categories for '{description}', awaiting the user's confirmation:\n"
        + "\n".join(lines)
        + "\n"
        + pre
        + question
        + " "
        + ASK_MESSAGE,
        data,
    )


def suggest_factor_categories(
    description: str,
    *,
    k: int = TOP_K,
    embed: Callable[[Sequence[str]], list[list[float]]] | None = None,
    fetch: Fetcher | None = None,
    rank: Ranker | None = None,
) -> ToolResult:
    """Up to three ranked categories for a spend description, for a person to confirm."""
    if not description.strip():
        return error("Cannot suggest a category: the description is empty.")
    try:
        candidates = retrieve(description, k=k, embed=embed, fetch=fetch)
        ranking = (rank or openai_ranker())(description, candidates) if candidates else None
    except (DatabaseNotConfiguredError, EmbeddingNotConfiguredError) as exc:
        return error(f"Cannot suggest a category: {exc}")
    except psycopg.Error as exc:
        return error(f"Database error while suggesting a category: {exc}")
    return _suggest(description, candidates, ranking)


def confirm_factor_category(
    description: str,
    category: str,
    offered: Sequence[str],
    *,
    lookup: Lookup | None = None,
) -> ToolResult:
    """The factor for a category the user confirmed, by exact SQL.

    `offered` is the candidates shown for this description. A category outside it is refused: the
    agent relays what the user said, and a category nobody was shown is not a confirmation.
    """
    if category not in offered:
        return error(
            f"'{category}' was not one of the categories offered for '{description}', so it "
            "cannot be treated as the user's confirmation. Use a category id exactly as listed "
            "in the suggestions or the other candidates, or call without confirmed_category to "
            "get suggestions."
        )
    fetched = (lookup or lookup_emission_factor)(category, EPA_UNIT, EPA_FACTOR_YEAR)
    if fetched.status != "ok":
        return fetched
    return ok(
        {
            "description": description,
            "chosen_category": category,
            "confirmed_by_user": True,
            **(fetched.data or {}),
        },
        f"'{description}' categorised as {category}, confirmed by the user. "
        "Spend-based Scope 3 is indicative, with high uncertainty. " + fetched.message,
    )


__all__ = [
    "EPA_FACTOR_YEAR",
    "EPA_UNIT",
    "SUGGESTION_DESIGN_FROZEN",
    "SUGGESTIONS_SHOWN",
    "TOP_K",
    "Candidate",
    "CategoryRanking",
    "Suggestion",
    "confirm_factor_category",
    "judge_fingerprint",
    "openai_ranker",
    "retrieve",
    "suggest_factor_categories",
]
