"""The spend-item audit log row: what is recorded for a suggestion, a confirmation, and an item
nothing could be suggested for."""

from datetime import date
from decimal import Decimal

from carbon_r.spend_log import build_row, record_spend_item
from carbon_r.tools.base import error, no_results, ok

CONFIRMED = ok(
    {
        "chosen_category": "naics_311211",
        "confirmed_by_user": True,
        "factor": {"unit": "kg CO2e/2022 USD, purchaser price", "year_used": 2022},
    },
    "categorised, confirmed by the user",
)
SUGGESTED = no_results(
    "Suggested categories, awaiting the user's confirmation",
    {
        "awaiting_confirmation": True,
        "suggestions": [{"category": "naics_311211", "title": "Flour Milling", "reason": "flour"}],
        "needs_to_know": "Is it for baking or for noodles?",
        "judge_reasoning": "flour milling fits",
        "candidates": [{"category": "naics_311211"}],
    },
)
NOTHING_FITS = no_results(
    "Please categorise this item: no candidate fits",
    {
        "awaiting_confirmation": True,
        "suggestions": [],
        "needs_to_know": "What was bought?",
        "judge_reasoning": "vague",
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


def test_a_confirmation_records_the_category_the_factor_identity_and_the_fx():
    row = build_row(
        "s1",
        "flour",
        CONFIRMED,
        amount=Decimal("1000"),
        currency="sgd",
        spent_on=date(2025, 3, 3),
        spend=SPEND,
        confirmed=True,
    )
    assert row["status"] == "confirmed"
    assert (row["chosen_category"], row["category_year"]) == ("naics_311211", 2022)
    assert row["currency"] == "SGD"
    assert (row["fx_rate"], row["amount_usd"]) == (Decimal("0.75"), Decimal("750.00"))


def test_no_model_confidence_is_recorded_any_more():
    """The matcher no longer gates on the model's own confidence, so there is none to log."""
    assert build_row("s1", "flour", CONFIRMED)["confidence"] is None


def test_a_suggestion_records_what_was_shown_and_the_question_asked():
    row = build_row("s1", "flour", SUGGESTED)
    assert row["status"] == "suggested"
    assert row["chosen_category"] is None and row["category_unit"] is None
    assert row["needs_to_know"] == "Is it for baking or for noodles?"
    assert row["reasoning"] == "flour milling fits"
    assert row["suggestions"] is not None


def test_an_item_nothing_could_be_suggested_for_has_no_category_and_says_why():
    row = build_row("s1", "supplies", NOTHING_FITS)
    assert row["status"] == "needs_category"
    assert row["refusal_level"] == "declined"
    assert row["suggestions"] is None
    assert row["needs_to_know"] == "What was bought?"


def test_no_fx_columns_when_nothing_was_converted():
    row = build_row("s1", "flour", CONFIRMED)
    assert row["fx_rate"] is None and row["amount_usd"] is None


def test_a_failed_match_is_not_logged():
    result = record_spend_item("s1", "flour", error("boom"))
    assert result.status == "error"


def test_the_ledger_a_row_came_from_is_recorded_with_its_name():
    row = build_row(
        "s1", "flour", CONFIRMED, document_id="doc_ledger", document_name="ledger_2025.pdf"
    )
    assert (row["document_id"], row["document_name"]) == ("doc_ledger", "ledger_2025.pdf")


def test_a_spend_typed_in_the_chat_records_no_document():
    row = build_row("s1", "flour", CONFIRMED)
    assert row["document_id"] is None and row["document_name"] is None
