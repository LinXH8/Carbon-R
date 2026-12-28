"""`match_factor_category` - a spend description to a factor CATEGORY, or "please categorise".

CLAUDE.md rule 3 allows similarity search for exactly one thing besides methodology prose:
matching a spend description to a factor category. This tool is that thing, and it stops
there. The chain is:

    embed the description  ->  the TOP_K nearest category names (`factor_category_embeddings`)
    ->  a judging model picks ONE of them, or none, with a reason and a confidence
    ->  Python checks the pick  ->  exact SQL fetches the factor for that category.

The factor VALUE never comes from the embedding or the judge. It comes from
`lookup_emission_factor`, by `(category, unit, year)`, with its full provenance. The judge
only ever names a category, and Python refuses a name that is not one of the candidates it
was shown.

Every way of not knowing is a `no_results` whose message tells the agent to ask the user to
categorise the item (rule 7: never guess, never take the nearest category quietly):

    retrieval   the nearest category name is below RETRIEVAL_FLOOR: nothing is remotely close
    declined    the judge chose none of the candidates
    invalid     the judge named something that was not a candidate (never trusted)
    low         the judge's confidence is below CONFIDENCE_THRESHOLD

**The thresholds and TOP_K are FROZEN**, chosen from the dev split of the hand-labelled spend
key (`scripts/eval_spend.py --split dev`, recorded in docs/blocks/TIER3_BLOCK2.md) before the
test split was run. The rule applied: no wrong match on dev first (a wrong figure is worse
than an item put back, rule 7), then the most exact matches. The retrieval floor did not
change any dev result, so it is a guard against nonsense input and was not tuned. Dev has 27
items, so the values are a cautious choice, not a precise optimum.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from carbon_r.config import get_settings
from carbon_r.db import DatabaseNotConfiguredError, connect
from carbon_r.rag.embed import EmbeddingNotConfiguredError, configured_model, to_pgvector
from carbon_r.tools.base import ToolResult, error, no_results, ok
from carbon_r.tools.factors import lookup_emission_factor
from carbon_r.tracing import generation_name

# Candidates shown to the judge. 10, not 5: on dev the author's label was among the top 5 for
# 15 of 24 categorisable items and among the top 10 for 20.
TOP_K = 10

# Cosine similarity of the nearest category name below which nothing is shown to the judge.
RETRIEVAL_FLOOR = 0.30
# The judge's own confidence (0-1) below which its pick is not used.
CONFIDENCE_THRESHOLD = 0.90
THRESHOLDS_FROZEN = True
# The splits the values above were chosen on. A split listed here is not held out: results on
# it are tuning results. Once `test` has been seen (it was, 2026-12-16: 10 of 23 exact against
# dev's 15) it joined the tuning pool, and a fresh `holdout` split is the held-out one. The
# pool sweep (spend_pool_20261216T112940Z) kept confidence 0.90 under the pre-registered rule.
TUNED_ON: tuple[str, ...] = ("dev", "test")


def split_gate(split: str) -> str | None:
    """Why an eval may not run on `split` now, or None. Shared by the spend evals.

    `holdout` is the one split that must stay unseen: it refuses to run until a retune has
    been done on the pool (dev and the spent test split), and refuses again once it has itself
    been used to choose anything.
    """
    if split == "holdout":
        if "holdout" in TUNED_ON:
            return (
                "The thresholds were chosen using the holdout split, so it is no longer held out."
            )
        if not {"dev", "test"} <= set(TUNED_ON):
            return "Retune on the pool (dev + test) and freeze it before running the holdout."
    return None


# The factor year the EPA rows are published for: the year of the GHG data and of the
# dollar. It is the factor's own year, not the spend's; the mismatch is disclosed instead.
EPA_FACTOR_YEAR = 2022
EPA_UNIT = "kg CO2e/2022 USD, purchaser price"

RefusalLevel = Literal["retrieval", "declined", "invalid", "low"]

ASK_MESSAGE = (
    "Do not guess a category and do not leave this item out silently. Tell the user it "
    "could not be categorised, show the candidates, and ask them which one it is or what "
    "was bought."
)


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    category: str
    title: str
    unit: str
    year: int
    similarity: float


class CategoryChoice(BaseModel):
    """What the judging model returns. Its pick is checked, not believed.

    Field order is the order the model writes them in: the reasoning first, then the pick,
    then the confidence, so the confidence is stated after the model has argued the case."""

    model_config = ConfigDict(extra="forbid")

    reasoning: str = Field(
        description="One or two sentences: why this category fits, or why none does"
    )
    chosen_category: str | None = Field(
        description="The category id of exactly one candidate, or null if none fits"
    )
    confidence: float = Field(
        ge=0.0, le=1.0, description="0-1: how sure you are that the item belongs in that category"
    )


JUDGE_INSTRUCTION = """\
You are matching a purchase to a category of goods or services, so that an emission factor \
for that category can be looked up afterwards. You do not know or choose any emission \
factor; you only choose a category.

Rules:
- Choose from the candidates below only. Never invent or edit a category id.
- If none of the candidates describes what was bought, set chosen_category to null.
- Do not choose the closest candidate just because something has to be chosen.
- A vague description ("miscellaneous", "supplies", "services") that could belong to many \
categories is a reason for a low confidence or null.
- Write the reasoning first, then chosen_category, then confidence. Confidence is between \
0 and 1 and must agree with the reasoning.

Purchase: {description}

Candidates:
{candidates}
"""


def judge_fingerprint() -> str:
    """The instruction and the output schema, field order included. Evals put it in their
    cache keys so a changed prompt or schema never reuses an old judgement."""
    schema = json.dumps(CategoryChoice.model_json_schema())
    return hashlib.sha256(f"{JUDGE_INSTRUCTION}\x1f{schema}".encode()).hexdigest()[:16]


Fetcher = Callable[[list[float], int], list[dict[str, Any]]]
Judge = Callable[[str, Sequence[Candidate]], CategoryChoice]
Lookup = Callable[[str, str, int], ToolResult]

_SEARCH_SQL = """
select category, text as title, unit, year,
       1 - (embedding <=> %(query)s::vector) as similarity
from factor_category_embeddings
where embedding_model = %(embedding_model)s
order by embedding <=> %(query)s::vector, category
limit %(k)s
"""


def _candidate_data(candidates: Sequence[Candidate]) -> list[dict]:
    return [c.model_dump(mode="json") | {"similarity": round(c.similarity, 4)} for c in candidates]


def _resolve(
    description: str,
    candidates: Sequence[Candidate],
    choice: CategoryChoice | None,
    *,
    retrieval_floor: float = RETRIEVAL_FLOOR,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
) -> tuple[ToolResult | None, Candidate | None]:
    """The whole decision, with no database, model or network. Pure.

    Returns `(refusal, None)` when the item must be put back to the user, or `(None,
    candidate)` when the pick holds up and the factor may be fetched."""
    context: dict[str, Any] = {
        "description": description,
        "retrieval_floor": retrieval_floor,
        "confidence_threshold": confidence_threshold,
        "thresholds_frozen": THRESHOLDS_FROZEN,
    }
    if not candidates:
        return no_results(
            "No factor categories are loaded for this embedding model, so nothing can be "
            "matched. Run scripts/embed_factor_categories.py. " + ASK_MESSAGE,
            context | {"refusal_level": "retrieval", "best_similarity": None},
        ), None

    context["candidates"] = _candidate_data(candidates)
    best = candidates[0]
    context["best_similarity"] = round(best.similarity, 4)
    if best.similarity < retrieval_floor:
        return no_results(
            f"Please categorise this item: nothing in the factor categories is close to "
            f"'{description}' (nearest is '{best.title}', similarity {best.similarity:.3f}). "
            + ASK_MESSAGE,
            context | {"refusal_level": "retrieval"},
        ), None

    if choice is None:
        raise ValueError("A choice is required once the retrieval floor is passed.")

    context |= {
        "judge_reasoning": choice.reasoning,
        "judge_chosen_category": choice.chosen_category,
        "judge_confidence": choice.confidence,
    }
    if choice.chosen_category is None:
        return no_results(
            f"Please categorise this item: none of the candidates fits '{description}'. "
            + ASK_MESSAGE,
            context | {"refusal_level": "declined"},
        ), None

    by_category = {c.category: c for c in candidates}
    chosen = by_category.get(choice.chosen_category)
    if chosen is None:
        return no_results(
            f"Please categorise this item: the match for '{description}' named a category "
            "that was not among the candidates, so it was not used. " + ASK_MESSAGE,
            context | {"refusal_level": "invalid"},
        ), None

    if choice.confidence < confidence_threshold:
        return no_results(
            f"Please categorise this item: '{description}' might be '{chosen.title}' but the "
            f"confidence ({choice.confidence:.2f}) is below {confidence_threshold}. " + ASK_MESSAGE,
            context | {"refusal_level": "low", "tentative_category": chosen.category},
        ), None

    return None, chosen


def _db_fetch(vector: list[float], k: int) -> list[dict[str, Any]]:
    params = {"query": to_pgvector(vector), "embedding_model": configured_model(), "k": k}
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(_SEARCH_SQL, params).fetchall()


def openai_judge(usage: list[dict] | None = None) -> Judge:
    from carbon_r.llm import openai_client

    settings = get_settings()
    client = openai_client()

    def judge(description: str, candidates: Sequence[Candidate]) -> CategoryChoice:
        listing = "\n".join(f"- {c.category}: {c.title}" for c in candidates)
        response = client.responses.parse(
            model=settings.openai_model,
            input=JUDGE_INSTRUCTION.format(description=description, candidates=listing),
            text_format=CategoryChoice,
            **generation_name("match-category"),
        )
        if usage is not None and getattr(response, "usage", None) is not None:
            usage.append(response.usage.model_dump())
        if response.output_parsed is None:
            raise RuntimeError(f"Judge returned no parsed output (status {response.status!r})")
        return response.output_parsed

    return judge


def retrieve(
    description: str,
    *,
    k: int = TOP_K,
    embed: Callable[[Sequence[str]], list[list[float]]] | None = None,
    fetch: Fetcher | None = None,
) -> list[Candidate]:
    """The ranked candidates, with no floor and no judge. The eval scores this directly."""
    if embed is None:
        from carbon_r.rag.embed import openai_embedder

        embed = openai_embedder()
    (vector,) = embed([description])
    return [Candidate(**row) for row in (fetch or _db_fetch)(vector, k)]


def match_factor_category(
    description: str,
    *,
    k: int = TOP_K,
    retrieval_floor: float = RETRIEVAL_FLOOR,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    embed: Callable[[Sequence[str]], list[list[float]]] | None = None,
    fetch: Fetcher | None = None,
    judge: Judge | None = None,
    lookup: Lookup | None = None,
) -> ToolResult:
    """The factor category for a spend description, with its exact factor, or no_results."""
    if not description.strip():
        return error("Cannot match a category: the description is empty.")
    try:
        candidates = retrieve(description, k=k, embed=embed, fetch=fetch)
        choice = None
        if candidates and candidates[0].similarity >= retrieval_floor:
            choice = (judge or openai_judge())(description, candidates)
    except (DatabaseNotConfiguredError, EmbeddingNotConfiguredError) as exc:
        return error(f"Cannot match a category: {exc}")
    except psycopg.Error as exc:
        return error(f"Database error during category matching: {exc}")

    refusal, chosen = _resolve(
        description,
        candidates,
        choice,
        retrieval_floor=retrieval_floor,
        confidence_threshold=confidence_threshold,
    )
    if refusal is not None:
        return refusal
    assert chosen is not None and choice is not None

    # The value comes from exact SQL, by the chosen category's own identity. Never from the
    # embedding, never from the judge.
    fetched = (lookup or lookup_emission_factor)(chosen.category, chosen.unit, chosen.year)
    if fetched.status != "ok":
        return fetched
    data = {
        "description": description,
        "chosen_category": chosen.category,
        "category_title": chosen.title,
        "confidence": choice.confidence,
        "reasoning": choice.reasoning,
        "thresholds_frozen": THRESHOLDS_FROZEN,
        "candidates": _candidate_data(candidates),
        **(fetched.data or {}),
    }
    return ok(
        data,
        f"'{description}' matched to '{chosen.title}' (confidence {choice.confidence:.2f}; "
        "a model's choice, recorded for review). Spend-based Scope 3 is indicative, with "
        f"high uncertainty. {fetched.message}",
    )


__all__ = [
    "CONFIDENCE_THRESHOLD",
    "RETRIEVAL_FLOOR",
    "THRESHOLDS_FROZEN",
    "CategoryChoice",
    "Candidate",
    "judge_fingerprint",
    "match_factor_category",
    "retrieve",
]
