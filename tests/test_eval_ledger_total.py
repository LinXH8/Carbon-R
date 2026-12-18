"""The ledger-total eval's pure parts: the two scripted users, the row cases, the tolerance."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from eval_ledger_total import case_of, lazy_user, perfect_user, summarise, within_tolerance


def item(category="naics_311421", alts=()):
    return SimpleNamespace(
        category=category,
        categorisable=category is not None,
        acceptable_categories=({category, *alts} if category else set()),
    )


def shown(suggested=("naics_311421",), default="naics_311421"):
    return {"suggestions": [{"category": c} for c in suggested], "default": default}


def test_the_perfect_user_takes_the_key_code_when_it_is_suggested():
    assert perfect_user(shown(("naics_000001", "naics_311421")), item()) == "naics_311421"


def test_the_perfect_user_takes_an_accepted_alternate_when_the_main_code_is_missing():
    s = shown(("naics_000001", "naics_311941"))
    assert perfect_user(s, item(alts=("naics_311941",))) == "naics_311941"


def test_the_perfect_user_declines_when_nothing_accepted_is_suggested():
    assert perfect_user(shown(("naics_000001",)), item()) is None


def test_the_perfect_user_declines_a_row_the_key_has_no_category_for():
    assert perfect_user(shown(), item(category=None)) is None
    assert perfect_user(shown(), None) is None


def test_the_lazy_user_confirms_the_default_even_when_it_is_wrong_or_the_row_is_vague():
    assert lazy_user(shown(("naics_000001",), default="naics_000001"), item()) == "naics_000001"
    assert lazy_user(shown(default="naics_311421"), item(category=None)) == "naics_311421"


def test_the_lazy_user_confirms_nothing_when_there_is_no_default():
    assert lazy_user(shown(default=None), item()) is None
    assert lazy_user({"suggestions": [], "needs_to_know": None, "candidates": []}, item()) is None


@pytest.mark.parametrize(
    ("it", "sh", "confirmed", "expected"),
    [
        (item(), shown(), "naics_311421", "exact"),
        (item(alts=("naics_311941",)), shown(), "naics_311941", "acceptable"),
        (item(), shown(), "naics_000001", "wrong_category"),
        (item(category=None), shown(), "naics_311421", "none_row_counted"),
        (item(category=None), shown(), None, "none_row_left_out"),
        (item(), shown(("naics_000001",), default=None), None, "no_default"),
        (item(), shown(("naics_000001",)), None, "not_offered"),
        (None, shown(), "naics_311421", "not_in_key"),
    ],
)
def test_every_row_falls_in_exactly_one_case(it, sh, confirmed, expected):
    assert case_of(it, sh, confirmed) == expected


def test_the_tolerance_is_two_sided_and_inclusive():
    key = Decimal("1000")
    assert within_tolerance(Decimal("850"), key)
    assert within_tolerance(Decimal("1150"), key)
    assert not within_tolerance(Decimal("849.99"), key)
    assert not within_tolerance(Decimal("1150.01"), key)


def test_a_ledger_with_no_true_total_is_refused_not_scored():
    with pytest.raises(ValueError):
        within_tolerance(Decimal("0"), Decimal("0"))


def test_the_summary_pools_the_kg_and_counts_ledgers_per_split():
    rows = [
        {"split": "dev", "total_kg": "300", "key_total_kg": "400", "within_tolerance": False},
        {"split": "dev", "total_kg": "500", "key_total_kg": "500", "within_tolerance": True},
        {"split": "test", "total_kg": "100", "key_total_kg": "100", "within_tolerance": True},
    ]
    s = summarise(rows)
    assert s["all"]["within_tolerance"] == 2 and s["all"]["ledgers"] == 3
    assert s["all"]["share_of_true_kg"] == 0.9  # 900 of 1000, pooled, not an average of ratios
    assert s["dev"]["within_tolerance"] == 1 and s["test"]["ledgers"] == 1
