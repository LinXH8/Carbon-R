"""Purchase ledgers: the answer key, the generator, the rendering and the reading.

Offline throughout: the generator reads the committed spend key, the renderer is checked at
HTML level (no WeasyPrint needed), and extraction is exercised through `normalise_ledger` and
`build_result` with hand-written printed strings, so no model is called.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from carbon_r.agent.tools import Toolkit
from carbon_r.models.extraction_ledger import (
    ExtractedPurchaseLedger,
    PrintedCurrencyTotal,
    PrintedLedgerRow,
    activities_for_ledger,
    check_consistency_ledger,
    currency_code,
    normalise_ledger,
)
from carbon_r.models.purchase_ledger import LedgerRow, PurchaseLedger
from carbon_r.models.spend_key import load_spend_key
from carbon_r.synthgen.ledger import DEFAULT_SEED, ROWS_PER_LEDGER, build_ledgers
from carbon_r.synthgen.render import render_html
from carbon_r.tools.extract import build_result

KEY = load_spend_key()
LEDGERS = build_ledgers(KEY, DEFAULT_SEED)


def row(item_id="spend_001", ref="INV-10001", day=5, amount="100.00", currency="SGD"):
    return LedgerRow(
        item_id=item_id,
        reference=ref,
        date=date(2025, 3, day),
        description="fresh eggs",
        currency=currency,
        amount=Decimal(amount),
    )


def ledger(rows, totals, **overrides):
    fields = {
        "doc_id": "ledger_001",
        "generator_seed": 1,
        "generator_version": "test",
        "layout_id": "ledger_a",
        "split": "dev",
        "business_name": "Bank A Pte Ltd",
        "ledger_title": "Purchases ledger",
        "document_date": date(2025, 3, 31),
        "period_start": date(2025, 3, 1),
        "period_end": date(2025, 3, 30),
        "rows": tuple(rows),
        "currency_totals": totals,
    }
    return PurchaseLedger(**(fields | overrides))


# --- the answer key's own arithmetic ----------------------------------------------------


def test_a_consistent_ledger_is_accepted():
    built = ledger([row(), row("spend_002", "INV-10002", 6, "23.50")], {"SGD": Decimal("123.50")})
    assert built.currencies == ["SGD"]


def test_a_wrong_printed_total_is_rejected():
    with pytest.raises(ValueError, match="SGD total"):
        ledger([row(), row("spend_002", "INV-10002", 6, "23.50")], {"SGD": Decimal("123.51")})


def test_each_currency_is_totalled_on_its_own():
    rows = [row(), row("spend_002", "INV-10002", 6, "20.00", "USD")]
    built = ledger(rows, {"SGD": Decimal("100.00"), "USD": Decimal("20.00")})
    assert built.currency_totals["USD"] == Decimal("20.00")
    with pytest.raises(ValueError):
        ledger(rows, {"SGD": Decimal("120.00")})


def test_a_row_outside_the_period_is_rejected():
    with pytest.raises(ValueError, match="outside the ledger period"):
        ledger([row(day=5)], {"SGD": Decimal("100.00")}, period_start=date(2025, 3, 6))


def test_a_repeated_reference_is_rejected():
    with pytest.raises(ValueError, match="repeat"):
        ledger([row(), row("spend_002", "INV-10001", 6)], {"SGD": Decimal("200.00")})


def test_rows_out_of_date_order_are_rejected():
    with pytest.raises(ValueError, match="date order"):
        ledger([row(day=9), row("spend_002", "INV-10002", 6)], {"SGD": Decimal("200.00")})


def test_a_ledger_cannot_be_printed_before_its_period_ends():
    with pytest.raises(ValueError, match="before its period"):
        ledger([row()], {"SGD": Decimal("100.00")}, document_date=date(2025, 3, 29))


# --- the generator ----------------------------------------------------------------------


def test_every_key_item_appears_in_exactly_one_ledger():
    placed = [r.item_id for d in LEDGERS for r in d.rows]
    # `final2` has no ledgers by design: it is the unseen set, and ledgers made from it would
    # spend it before the matching result on it has been read.
    assert sorted(placed) == sorted(i.id for i in KEY.items if i.split != "final2")


def test_a_ledger_never_mixes_the_dev_and_test_splits():
    by_id = KEY.by_id()
    for d in LEDGERS:
        assert {by_id[r.item_id].split for r in d.rows} == {d.split}


def test_ledger_rows_carry_the_keys_inputs_unchanged():
    by_id = KEY.by_id()
    for d in LEDGERS:
        for r in d.rows:
            item = by_id[r.item_id]
            assert (r.description, r.amount, r.currency, r.date) == (
                item.description,
                item.amount,
                item.currency,
                item.spent_on,
            )


def test_ledgers_of_nine_rows_over_both_layouts():
    """Dev and test make six ledgers; a held-out set, once labelled, adds more of the same."""
    assert len([d for d in LEDGERS if d.split in ("dev", "test")]) == 6
    assert {len(d.rows) for d in LEDGERS} == {ROWS_PER_LEDGER}
    for split in ("dev", "test"):
        assert {d.layout_id for d in LEDGERS if d.split == split} == {"ledger_a", "ledger_b"}


def test_generation_is_deterministic():
    again = build_ledgers(KEY, DEFAULT_SEED)
    assert [d.model_dump() for d in again] == [d.model_dump() for d in LEDGERS]


def test_no_category_is_written_anywhere_on_a_ledger():
    """The ledger is an input. The category is the eval's key, joined by item id."""
    for d in LEDGERS:
        dumped = d.model_dump_json().lower()
        assert "naics" not in dumped
        assert "category" not in dumped


# --- the rendering ----------------------------------------------------------------------


def test_layout_a_prints_a_currency_column_and_a_total_per_currency():
    page = render_html(next(d for d in LEDGERS if d.layout_id == "ledger_a"))
    assert "<th>Currency</th>" in page
    assert "Total SGD" in page


def test_layout_b_groups_rows_under_month_headings_with_the_symbol_in_the_amount():
    d = next(d for d in LEDGERS if d.layout_id == "ledger_b")
    page = render_html(d)
    assert 'class="month"' in page
    assert "S$ " in page
    assert "<th>Currency</th>" not in page
    assert d.rows[0].reference in page


def test_every_row_and_total_the_key_holds_is_printed():
    for d in LEDGERS:
        page = render_html(d)
        for r in d.rows:
            assert r.description in page
            assert f"{r.amount:,.2f}" in page
        for total in d.currency_totals.values():
            assert f"{total:,.2f}" in page


# --- reading a ledger -------------------------------------------------------------------


def printed(reference="INV-1", date_="05 Mar 2025", desc="fresh eggs", cur="SGD", amount="100.00"):
    return PrintedLedgerRow(
        reference=reference, date=date_, description=desc, currency=cur, amount=amount
    )


def extracted(rows, totals=(), **fields):
    return ExtractedPurchaseLedger(
        business_name=fields.get("business_name", "Bank A Pte Ltd"),
        period_start="01 Mar 2025",
        period_end="30 Mar 2025",
        rows=list(rows),
        printed_totals=list(totals),
        notes=None,
    )


def test_rows_are_typed_with_exact_decimals_and_codes():
    normalised, problems = normalise_ledger(extracted([printed(amount="1,234.50")]))
    assert problems == []
    (only,) = normalised.rows
    assert only.amount == Decimal("1234.50")
    assert only.currency == "SGD"
    assert only.spent_on == date(2025, 3, 5)


def test_the_currency_may_be_on_the_amount_instead_of_a_column():
    normalised, problems = normalise_ledger(
        extracted(
            [printed(cur=None, amount="US$ 738.94", date_="29/08/2025")],
        )
    )
    assert problems == []
    assert normalised.rows[0].currency == "USD"
    assert normalised.rows[0].amount == Decimal("738.94")


def test_a_bare_dollar_sign_is_a_problem_not_a_guess():
    with pytest.raises(ValueError):
        currency_code(None, "$ 12.00")
    normalised, problems = normalise_ledger(extracted([printed(cur=None, amount="$ 12.00")]))
    assert normalised.rows == []
    assert [p.field for p in problems] == ["rows[1]"]


def test_an_unknown_currency_is_a_problem():
    _, problems = normalise_ledger(extracted([printed(cur="EUR")]))
    assert len(problems) == 1
    assert "not a currency" in problems[0].reason


def test_a_total_row_and_a_month_heading_are_not_purchases():
    rows = [
        printed(reference=None, date_=None, desc="April 2025", cur=None, amount=None),
        printed(),
        printed(reference=None, date_=None, desc="Total SGD", amount="100.00"),
    ]
    normalised, problems = normalise_ledger(extracted(rows))
    assert len(normalised.rows) == 1
    assert problems == []


def test_an_unreadable_row_is_one_problem_and_the_others_survive():
    rows = [printed(), printed(reference="INV-2", amount="twelve"), printed(reference="INV-3")]
    normalised, problems = normalise_ledger(extracted(rows))
    assert [r.reference for r in normalised.rows] == ["INV-1", "INV-3"]
    assert [p.field for p in problems] == ["rows[2]"]


def test_an_empty_page_yields_nothing_rather_than_an_empty_ledger():
    empty = ExtractedPurchaseLedger(
        business_name=None,
        period_start=None,
        period_end=None,
        rows=[],
        printed_totals=[],
        notes="blank page",
    )
    normalised, problems = normalise_ledger(empty)
    assert normalised is None
    assert problems[0].field == "(document)"


def test_printed_totals_are_read_per_currency():
    totals = [
        PrintedCurrencyTotal(currency="SGD", amount="100.00"),
        PrintedCurrencyTotal(currency="US$", amount="US$ 20.00"),
    ]
    normalised, _ = normalise_ledger(extracted([printed()], totals))
    assert normalised.printed_totals == {"SGD": Decimal("100.00"), "USD": Decimal("20.00")}


def test_a_skipped_row_shows_up_as_a_total_that_does_not_match():
    """The only signal a reader has that the list is incomplete."""
    totals = [PrintedCurrencyTotal(currency="SGD", amount="250.00")]
    normalised, _ = normalise_ledger(extracted([printed(amount="100.00")], totals))
    (flag,) = check_consistency_ledger(normalised)
    assert flag.expected == Decimal("100.00")
    assert flag.printed == Decimal("250.00")
    assert flag.fields == ("rows", "printed_totals")


def test_matching_totals_raise_no_flag():
    totals = [PrintedCurrencyTotal(currency="SGD", amount="100.00")]
    normalised, _ = normalise_ledger(extracted([printed()], totals))
    assert check_consistency_ledger(normalised) == []


def test_a_ledger_reading_holds_rows_and_no_activity():
    normalised, _ = normalise_ledger(extracted([printed()]))
    assert activities_for_ledger(normalised) == []


def test_the_tool_message_counts_rows_instead_of_saying_nothing_was_found():
    result = build_result(
        extracted([printed(), printed(reference="INV-2")]),
        Path("ledger_001.pdf"),
        kind="purchase_ledger",
        dpi=150,
        model="test",
    )
    assert result.status == "ok"
    assert "2 purchase row(s)" in result.message
    assert "no measurable activity" not in result.message
    assert result.data["activities"] == []
    assert len(result.data["normalised"]["rows"]) == 2


# --- what the agent is told to do with the rows -----------------------------------------


def test_the_hint_lists_each_row_and_forbids_adding_them_up():
    normalised, _ = normalise_ledger(extracted([printed(amount="4179.78")]))
    hint = Toolkit._ledger_hint(normalised.model_dump(mode="json"))
    assert "1) 2025-03-05 | fresh eggs | 4179.78 SGD" in hint
    assert "match_spend_item once per row" in hint
    assert "Never add the amounts yourself" in hint


def test_the_hint_tells_the_agent_which_ledger_to_cite():
    normalised, _ = normalise_ledger(extracted([printed()]))
    hint = Toolkit._ledger_hint(normalised.model_dump(mode="json"), "doc_ledger")
    assert "document_id 'doc_ledger'" in hint


def test_a_ledger_with_no_rows_says_there_is_nothing_to_categorise():
    hint = Toolkit._ledger_hint({"rows": []})
    assert "nothing to categorise" in hint
