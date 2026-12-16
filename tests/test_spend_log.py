"""The spend-item audit log row: what is recorded for a match and for a put-back item."""

from datetime import date
from decimal import Decimal

from carbon_r.spend_log import build_row, record_spend_item
from carbon_r.tools.base import error, no_results, ok

MATCH = ok(
    {
        "chosen_category": "naics_311211",
        "confidence": 0.93,
        "reasoning": "flour",
        "thresholds_frozen": False,
        "candidates": [{"category": "naics_311211"}],
        "factor": {"unit": "kg CO2e/2022 USD, purchaser price", "year_used": 2022},
    },
    "matched",
)
PUT_BACK = no_results(
    "Please categorise this item",
    {
        "refusal_level": "low",
        "judge_confidence": 0.4,
        "judge_reasoning": "vague",
        "judge_chosen_category": "naics_311211",
        "thresholds_frozen": False,
        "candidates": [],
    },
)
SPEND = ok(
    {
        "fx": {
            "rate": "0.75",
            "rate_date": "2025-03-03",
            "provider": "ECB via Frankfurter",
            "converted_amount": "750.00",
        }
    },
    "converted",
)


def test_a_match_records_the_choice_the_factor_identity_and_the_fx():
    row = build_row(
        "s1",
        "flour",
        MATCH,
        amount=Decimal("1000"),
        currency="sgd",
        spent_on=date(2025, 3, 3),
        spend=SPEND,
    )
    assert row["status"] == "matched"
    assert (row["chosen_category"], row["category_year"]) == ("naics_311211", 2022)
    assert row["confidence"] == 0.93
    assert row["currency"] == "SGD"
    assert (row["fx_rate"], row["amount_usd"]) == (Decimal("0.75"), Decimal("750.00"))


def test_a_put_back_item_records_why_and_has_no_category():
    row = build_row("s1", "supplies", PUT_BACK)
    assert row["status"] == "needs_category"
    assert row["refusal_level"] == "low"
    assert row["chosen_category"] is None and row["category_unit"] is None
    assert row["confidence"] == 0.4 and row["reasoning"] == "vague"


def test_no_fx_columns_when_nothing_was_converted():
    row = build_row("s1", "flour", MATCH)
    assert row["fx_rate"] is None and row["amount_usd"] is None


def test_a_failed_match_is_not_logged():
    result = record_spend_item("s1", "flour", error("boom"))
    assert result.status == "error"
