"""`match_factor_category`: every way of not knowing is a "please categorise", never a guess.

`_resolve` is pure and `match_factor_category` takes its embedder, fetcher, judge and factor
lookup as arguments, so nothing here needs a database, a key or the network.
"""

import pytest

from carbon_r.tools.base import ToolResult, ok
from carbon_r.tools.factor_match import (
    CONFIDENCE_THRESHOLD,
    EPA_FACTOR_YEAR,
    EPA_UNIT,
    RETRIEVAL_FLOOR,
    THRESHOLDS_FROZEN,
    Candidate,
    CategoryChoice,
    _resolve,
    match_factor_category,
)


def cand(code: str, title: str, similarity: float) -> Candidate:
    return Candidate(
        category=f"naics_{code}",
        title=title,
        unit=EPA_UNIT,
        year=EPA_FACTOR_YEAR,
        similarity=similarity,
    )


CANDIDATES = [
    cand("311211", "Flour Milling", 0.82),
    cand("311212", "Rice Milling", 0.61),
    cand("311230", "Breakfast Cereal Manufacturing", 0.47),
]


def choice(category: str | None, confidence: float = 0.93) -> CategoryChoice:
    return CategoryChoice(reasoning="r", chosen_category=category, confidence=confidence)


def test_a_clear_pick_above_both_thresholds_is_used():
    refusal, chosen = _resolve("flour", CANDIDATES, choice("naics_311211"))
    assert refusal is None
    assert chosen == CANDIDATES[0]


def test_nothing_close_is_put_back_to_the_user():
    far = [cand("311211", "Flour Milling", RETRIEVAL_FLOOR - 0.05)]
    refusal, chosen = _resolve("miscellaneous", far, None)
    assert chosen is None
    assert refusal.status == "no_results"
    assert refusal.data["refusal_level"] == "retrieval"
    assert "Please categorise this item" in refusal.message


def test_no_candidates_at_all_is_a_no_results_not_a_guess():
    refusal, chosen = _resolve("flour", [], None)
    assert chosen is None and refusal.status == "no_results"


def test_the_judge_choosing_none_is_put_back_to_the_user():
    refusal, chosen = _resolve("supplies", CANDIDATES, choice(None, 0.25))
    assert chosen is None
    assert refusal.data["refusal_level"] == "declined"
    assert "Please categorise this item" in refusal.message


def test_a_category_that_was_not_a_candidate_is_never_used():
    refusal, chosen = _resolve("flour", CANDIDATES, choice("naics_999999", 0.99))
    assert chosen is None
    assert refusal.data["refusal_level"] == "invalid"


def test_low_confidence_is_put_back_with_the_tentative_pick_named():
    refusal, chosen = _resolve(
        "grain", CANDIDATES, choice("naics_311211", CONFIDENCE_THRESHOLD - 0.015)
    )
    assert chosen is None
    assert refusal.data["refusal_level"] == "low"
    assert refusal.data["tentative_category"] == "naics_311211"


def test_confidence_exactly_at_the_threshold_is_accepted():
    refusal, chosen = _resolve("flour", CANDIDATES, choice("naics_311211", CONFIDENCE_THRESHOLD))
    assert refusal is None and chosen is not None


def test_the_result_reports_whether_the_thresholds_are_frozen():
    refusal, _ = _resolve("x", CANDIDATES, choice(None))
    assert refusal.data["thresholds_frozen"] is THRESHOLDS_FROZEN


# --- the whole tool, with fakes ---------------------------------------------------------


def rows(candidates):
    return [c.model_dump() for c in candidates]


def run(description, picked, *, lookup=None, candidates=CANDIDATES):
    judged: list = []

    def judge(question, shown):
        judged.append((question, list(shown)))
        return picked

    result = match_factor_category(
        description,
        embed=lambda texts: [[0.0] * 3 for _ in texts],
        fetch=lambda vector, k: rows(candidates),
        judge=judge,
        lookup=lookup,
    )
    return result, judged


def fake_lookup(calls):
    def lookup(category, unit, year):
        calls.append((category, unit, year))
        return ok({"factor": {"factor": "0.47", "category": category}}, "0.47 kg (EPA 2022)")

    return lookup


def test_the_factor_is_fetched_by_exact_identity_of_the_chosen_category():
    calls: list = []
    result, _ = run("flour", choice("naics_311211"), lookup=fake_lookup(calls))
    assert result.status == "ok"
    assert calls == [("naics_311211", EPA_UNIT, EPA_FACTOR_YEAR)]


def test_the_result_says_the_match_is_a_models_choice_and_indicative():
    result, _ = run("flour", choice("naics_311211"), lookup=fake_lookup([]))
    assert "indicative" in result.message and "high uncertainty" in result.message
    assert result.data["confidence"] == 0.93
    assert result.data["chosen_category"] == "naics_311211"


def test_no_factor_lookup_happens_when_the_item_is_put_back():
    calls: list = []
    result, _ = run("supplies", choice(None, 0.1), lookup=fake_lookup(calls))
    assert result.status == "no_results"
    assert calls == []


def test_the_judge_is_not_called_when_nothing_is_close():
    far = [cand("311211", "Flour Milling", 0.05)]
    result, judged = run("zzz", choice("naics_311211"), candidates=far)
    assert result.status == "no_results"
    assert judged == []


def test_a_missing_factor_is_a_no_results_not_a_fallback():
    def missing(category, unit, year):
        return ToolResult(status="no_results", data=None, message="not loaded")

    result, _ = run("flour", choice("naics_311211"), lookup=missing)
    assert result.status == "no_results"


def test_an_empty_description_is_an_error():
    assert match_factor_category("  ").status == "error"


def test_the_judge_is_shown_names_never_factor_values():
    _, judged = run("flour", choice("naics_311211"), lookup=fake_lookup([]))
    shown = judged[0][1]
    assert all(isinstance(c, Candidate) for c in shown)
    assert not any(hasattr(c, "factor") for c in shown)


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_confidence_outside_zero_to_one_is_refused_at_the_boundary(confidence):
    with pytest.raises(ValueError):
        CategoryChoice(reasoning="r", chosen_category=None, confidence=confidence)
