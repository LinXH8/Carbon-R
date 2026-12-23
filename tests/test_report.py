"""`build_report` against totals computed by hand.

Expected figures are not taken from the code under test. 100 litres x 2.66155 kg CO2e/litre
is 266.155 kg; 1,000 kWh x 0.402 is 402 kg; the total is 668.155 kg. Both are exact at the
three decimal places `calculate_emissions` keeps, so a second case (three lines of 0.0005 kg)
pins the exact-sum rule, where rounding each line first gives a different total.

No database, no API key.
"""

from datetime import date
from decimal import Decimal

from carbon_r.models.activity import Activity
from carbon_r.models.factors import FactorCitation
from carbon_r.tools.calculate import calculate_emissions
from carbon_r.tools.report import build_report, carbon_tax_note


def _factor(**kw) -> FactorCitation:
    base = {
        "category": "fuel_diesel",
        "factor": Decimal("2.66155"),
        "unit": "kg CO2e / litres",
        "year_requested": 2026,
        "year_used": 2026,
        "publisher": "Test Publisher",
        "source_document": "Test conversion factors 2026",
        "source_url": "https://example.test/factors",
        "source_page": "sheet 'Fuels', row 1",
        "retrieved_at": date(2026, 10, 18),
        "jurisdiction": "UK",
        "verified": True,
        "scope": 1,
        "method": "combustion",
        "gas_basis": "CO2e",
    }
    return FactorCitation(**{**base, **kw})


def _activity(kind: str, amount: str, unit: str) -> Activity:
    return Activity(kind=kind, amount=Decimal(amount), unit=unit, source_field="test")


def _calc(pairs, ref="calc_1", docs=("doc_1",), activity_refs=("act_1",)) -> dict:
    result = calculate_emissions(pairs=[{"activity": a, "factor": f} for a, f in pairs])
    assert result.status == "ok"
    return result.data | {
        "calculation_ref": ref,
        "document_ids": list(docs),
        "activity_refs": list(activity_refs),
    }


DIESEL = (_activity("diesel", "100", "litres"), _factor())
ELECTRICITY = (
    _activity("electricity", "1000", "kWh"),
    _factor(
        category="electricity_grid_sg",
        factor=Decimal("0.402"),
        unit="kg CO2 / kWh",
        publisher="EMA",
        jurisdiction="SG",
        scope=2,
        method="location-based",
        gas_basis="CO2",
    ),
)


def test_totals_are_summed_in_python_from_the_lines():
    calcs = {
        "calc_1": _calc([DIESEL]),
        "calc_2": _calc([ELECTRICITY], ref="calc_2", docs=("doc_2",), activity_refs=("act_2",)),
    }
    result = build_report(calcs)
    assert result.status == "ok"
    assert result.data["total_kg_co2e"] == "668.155"
    assert result.data["total_tonnes_co2e"] == "0.668155"
    assert result.data["kg_co2e_by_scope"] == {"1": "266.155", "2": "402.000"}
    assert [i["line_no"] for i in result.data["items"]] == [1, 2]


def test_the_total_is_summed_from_exact_products_not_rounded_lines():
    # 0.0005 kg each: rounded lines are 0.001 each (0.003), the exact sum is 0.0015 -> 0.002.
    tiny = (_activity("diesel", "1", "litres"), _factor(factor=Decimal("0.0005")))
    calcs = {
        f"calc_{n}": _calc([tiny], ref=f"calc_{n}", activity_refs=(f"act_{n}",)) for n in (1, 2, 3)
    }
    result = build_report(calcs)
    assert result.data["total_kg_co2e"] == "0.002"


def test_every_item_carries_its_source_and_inputs():
    result = build_report(
        {"calc_1": _calc([DIESEL])},
        activity_documents={"act_1": "doc_1"},
        document_names={"doc_1": "fuel_statement.pdf"},
    )
    item = result.data["items"][0]
    assert item["document_id"] == "doc_1"
    assert item["document_name"] == "fuel_statement.pdf"
    assert item["source_page"] == 1
    assert item["activity"]["amount"] == "100"
    factor = item["factor"]
    assert (factor["publisher"], factor["year_used"], factor["unit"]) == (
        "Test Publisher",
        2026,
        "kg CO2e / litres",
    )
    assert factor["source_document"] and factor["source_page"]
    assert (item["factor_category"], item["factor_unit"], item["factor_year"]) == (
        "fuel_diesel",
        "kg CO2e / litres",
        2026,
    )
    assert "266.155" in item["derivation"]


def test_a_line_with_no_known_document_has_no_page():
    item = build_report({"calc_1": _calc([DIESEL])}).data["items"][0]
    assert item["document_id"] is None and item["source_page"] is None


def test_each_line_finds_its_own_document_when_a_calculation_spans_two():
    calc = _calc([DIESEL, ELECTRICITY], docs=("doc_1", "doc_2"), activity_refs=("act_1", "act_2"))
    result = build_report({"calc_1": calc}, activity_documents={"act_1": "doc_1", "act_2": "doc_2"})
    assert [i["document_id"] for i in result.data["items"]] == ["doc_1", "doc_2"]


def test_the_spend_item_behind_a_line_is_linked():
    result = build_report({"calc_1": _calc([DIESEL])}, spend_item_ids={"act_1": 17})
    assert result.data["items"][0]["spend_item_id"] == 17


def test_disclosures_are_pooled_and_never_assured():
    result = build_report({"calc_1": _calc([DIESEL])})
    assert result.data["disclosures"]["non_singapore_factor"] is True
    assert result.data["disclosures"]["not_assured"] is True


def test_no_calculations_is_no_results_not_an_empty_report():
    assert build_report({}).status == "no_results"


def test_a_calculation_without_lines_is_an_error():
    assert build_report({"calc_1": {"lines": []}}).status == "error"


def test_tax_note_below_the_threshold_shows_no_cost():
    note = carbon_tax_note(Decimal("266.16"))
    assert note["reaches_threshold"] is False
    assert note["indicative_tax_sgd"] is None and note["rate_sgd_per_tonne"] is None
    assert "does not apply" in note["text"]
    assert "Scope 2" in note["text"]


def test_tax_note_at_the_threshold_shows_tonnes_at_the_rate_as_indicative():
    note = carbon_tax_note(Decimal("25000000"))  # 25,000 t
    assert note["reaches_threshold"] is True
    assert note["indicative_tax_sgd"] == "1125000.00"  # 25,000 t x S$45
    assert "indicative" in note["text"]


def test_tax_note_just_under_the_threshold_does_not_reach_it():
    assert carbon_tax_note(Decimal("24999999.99"))["reaches_threshold"] is False


def test_the_report_tax_note_uses_scope_1_only():
    calcs = {
        "calc_1": _calc([ELECTRICITY], activity_refs=("act_1",)),
    }
    note = build_report(calcs).data["tax_note"]
    assert note["scope1_tonnes_co2e"] == "0.000"


# --- what a reader sees: names, not keys, and a source said once ----------------------------


def test_a_factor_is_named_for_a_reader_not_by_its_database_key():
    from carbon_r.tools.report import factor_label

    assert factor_label({"category": "fuel_diesel"}) == "diesel"
    assert factor_label({"category": "fuel_lpg"}) == "LPG"
    assert factor_label({"category": "electricity_grid_sg"}) == "Singapore grid electricity"
    spend = {"category": "naics_311211", "notes": "Flour Milling. Spend-based factor in 2022 USD."}
    assert factor_label(spend) == "Flour Milling"
    assert factor_label({"category": "some_new_category"}) == "some new category"


def test_a_source_and_its_page_are_not_printed_twice():
    from carbon_r.tools.report import join_source

    assert join_source("Example Statistics 2025, Table 7.3", "Table 7.3") == (
        "Example Statistics 2025, Table 7.3"
    )
    assert join_source("UK factors 2025, full set, sheet 'Fuels'", "sheet 'Fuels', row 35") == (
        "UK factors 2025, full set, sheet 'Fuels', row 35"
    )
    assert join_source("Some report", "page 12") == "Some report; page 12"
    assert join_source("Some report", None) == "Some report"
