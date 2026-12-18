"""Suggest-and-confirm: the model proposes, a person decides, and nothing is a figure until then.

Offline throughout: `_suggest` is pure, and the tools take their embedder, fetcher, ranker and
lookup as arguments.
"""

import pytest

from carbon_r.tools.base import error, ok
from carbon_r.tools.factor_suggest import (
    SUGGESTIONS_SHOWN,
    Candidate,
    CategoryRanking,
    Suggestion,
    _describe,
    _suggest,
    confirm_factor_category,
    judge_fingerprint,
    suggest_factor_categories,
)

UNIT = "kg CO2e/2022 USD, purchaser price"


def cand(code, title, similarity=0.5, term=None):
    return Candidate(
        category=f"naics_{code}",
        title=title,
        unit=UNIT,
        year=2022,
        similarity=similarity,
        matched_term=term,
    )


CANDIDATES = [
    cand("311421", "Fruit and Vegetable Canning", 0.62, term="ketchup"),
    cand("311941", "Mayonnaise, Dressing, and Other Prepared Sauce Manufacturing", 0.58),
    cand("311911", "Roasted Nuts and Peanut Butter Manufacturing", 0.31),
    cand("311999", "All Other Miscellaneous Food Manufacturing", 0.3),
]


def ranking(*categories, needs=None, reasoning="why"):
    return CategoryRanking(
        reasoning=reasoning,
        suggestions=[Suggestion(category=c, reason=f"{c} fits") for c in categories],
        needs_to_know=needs,
    )


# --- the decision ----------------------------------------------------------------------


def test_suggestions_are_never_ok_and_never_carry_a_factor():
    result = _suggest("ketchup", CANDIDATES, ranking("naics_311421"))
    assert result.status == "no_results"
    assert result.data["awaiting_confirmation"] is True
    assert "factor" not in result.data


def test_a_clear_item_gets_a_default_and_an_unclear_one_does_not():
    clear = _suggest("ketchup", CANDIDATES, ranking("naics_311421", "naics_311941"))
    assert clear.data["default"] == "naics_311421"
    unclear = _suggest(
        "ketchup", CANDIDATES, ranking("naics_311421", needs="Is it bottled or bulk?")
    )
    assert unclear.data["default"] is None
    assert unclear.data["needs_to_know"] == "Is it bottled or bulk?"
    assert "Is it bottled or bulk?" in unclear.message
    assert "No default is suggested" in unclear.message


def test_a_category_the_judge_invented_is_never_shown():
    result = _suggest("x", CANDIDATES, ranking("naics_000000", "naics_311421"))
    assert [s["category"] for s in result.data["suggestions"]] == ["naics_311421"]


def test_a_repeated_suggestion_is_shown_once():
    result = _suggest("x", CANDIDATES, ranking("naics_311421", "naics_311421", "naics_311941"))
    assert [s["category"] for s in result.data["suggestions"]] == ["naics_311421", "naics_311941"]


def test_at_most_five_are_shown_and_the_rest_stay_available():
    more = [*CANDIDATES, cand("311111", "Dog and Cat Food Manufacturing"), cand("311119", "Other")]
    result = _suggest("x", more, ranking(*(c.category for c in more)))
    assert len(result.data["suggestions"]) == SUGGESTIONS_SHOWN == 5
    assert [c["category"] for c in result.data["other_candidates"]] == ["naics_311119"]


def test_the_default_rule_is_unchanged_by_showing_more():
    """A default is the first suggestion, and only when the judge set no question."""
    more = [*CANDIDATES, cand("311111", "Dog and Cat Food Manufacturing")]
    codes = [c.category for c in more]
    assert _suggest("x", more, ranking(*codes)).data["default"] == codes[0]
    assert _suggest("x", more, ranking(*codes, needs="Which kind?")).data["default"] is None


def test_the_index_term_that_matched_is_shown_with_the_suggestion():
    result = _suggest("ketchup", CANDIDATES, ranking("naics_311421"))
    assert result.data["suggestions"][0]["matched_term"] == "ketchup"
    assert 'matched Census index term "ketchup"' in result.message


def test_nothing_that_fits_asks_what_was_bought_and_shows_no_default():
    result = _suggest("supplies", CANDIDATES, ranking(needs="What kind of supplies, and what for?"))
    assert result.data["suggestions"] == [] and result.data["default"] is None
    assert result.message.startswith("Please categorise this item")
    assert "What kind of supplies" in result.message


def test_every_invented_suggestion_leaves_nothing_to_confirm():
    result = _suggest("x", CANDIDATES, ranking("naics_000000"))
    assert result.data["suggestions"] == []
    assert result.message.startswith("Please categorise this item")


def test_no_candidates_means_nothing_to_suggest_and_says_how_to_fix_it():
    result = _suggest("x", [], None)
    assert result.status == "no_results" and "embed_factor_categories" in result.message


def test_the_message_tells_the_agent_not_to_choose_for_the_user():
    result = _suggest("ketchup", CANDIDATES, ranking("naics_311421"))
    assert "do not choose a category for the user" in result.message.lower()


def test_the_judge_is_shown_which_term_matched():
    assert '(Census index term matched: "ketchup")' in _describe(CANDIDATES[0])
    assert "Census index term" not in _describe(CANDIDATES[1])


def test_the_fingerprint_changes_with_the_schema(monkeypatch):
    before = judge_fingerprint()
    import carbon_r.tools.factor_suggest as module

    monkeypatch.setattr(module, "JUDGE_INSTRUCTION", module.JUDGE_INSTRUCTION + " extra")
    assert judge_fingerprint() != before


# --- confirming ------------------------------------------------------------------------


def lookup_ok(category, unit, year):
    return ok({"factor": {"category": category, "factor": "0.35"}}, "looked up")


def test_a_category_that_was_not_offered_is_not_a_confirmation():
    result = confirm_factor_category("ketchup", "naics_999999", ["naics_311421"], lookup=lookup_ok)
    assert result.status == "error" and "not one of the categories offered" in result.message


def test_an_offered_category_is_looked_up_by_exact_sql_and_marked_confirmed():
    calls = []

    def lookup(category, unit, year):
        calls.append((category, unit, year))
        return lookup_ok(category, unit, year)

    result = confirm_factor_category("ketchup", "naics_311421", ["naics_311421"], lookup=lookup)
    assert result.status == "ok"
    assert result.data["confirmed_by_user"] is True
    assert calls == [("naics_311421", UNIT, 2022)]


def test_a_missing_factor_is_reported_not_papered_over():
    result = confirm_factor_category(
        "ketchup",
        "naics_311421",
        ["naics_311421"],
        lookup=lambda *a: error("no such factor"),
    )
    assert result.status == "error"


# --- the whole tool, with fakes --------------------------------------------------------


def rows(candidates):
    return [c.model_dump() for c in candidates]


def run(description="ketchup", *, rank=None, fetch=None):
    return suggest_factor_categories(
        description,
        embed=lambda texts: [[0.0] * 3 for _ in texts],
        fetch=fetch or (lambda vector, k: rows(CANDIDATES)),
        rank=rank or (lambda d, c: ranking("naics_311421")),
    )


def test_the_tool_returns_suggestions_for_a_description():
    result = run()
    assert result.status == "no_results"
    assert result.data["suggestions"][0]["category"] == "naics_311421"


def test_an_empty_description_is_an_error():
    assert run("   ").status == "error"


def test_the_ranker_sees_every_candidate_and_the_description():
    seen = {}

    def rank(description, candidates):
        seen["args"] = (description, [c.category for c in candidates])
        return ranking("naics_311421")

    run("tomato ketchup", rank=rank)
    assert seen["args"][0] == "tomato ketchup"
    assert seen["args"][1] == [c.category for c in CANDIDATES]


@pytest.mark.parametrize("n", [0])
def test_the_ranker_is_not_called_when_there_are_no_candidates(n):
    def rank(*_):
        raise AssertionError("the ranker must not run with nothing to rank")

    result = run(fetch=lambda vector, k: [], rank=rank)
    assert result.status == "no_results"
