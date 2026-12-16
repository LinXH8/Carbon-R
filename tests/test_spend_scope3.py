"""Spend-based Scope 3 end to end in Python: convert, calculate, allocate. No network."""

from datetime import date
from decimal import Decimal

from carbon_r.tools.base import ok
from carbon_r.tools.calculate import calculate_emissions
from carbon_r.tools.company_year import allocate_scope3
from carbon_r.tools.spend import spend_activity

EPA_UNIT = "kg CO2e/2022 USD, purchaser price"


def epa_factor(value="0.532"):
    return {
        "category": "naics_111110",
        "factor": value,
        "unit": EPA_UNIT,
        "year_requested": 2022,
        "year_used": 2022,
        "substituted": False,
        "publisher": "U.S. Environmental Protection Agency, Office of Research and Development",
        "source_document": "Supply Chain GHG Emission Factors v1.3",
        "source_url": "https://doi.org/10.23719/1531143",
        "source_page": "NAICS 2017 code 111110",
        "retrieved_at": "2026-12-14",
        "jurisdiction": "US",
        "verified": True,
        "scope": 3,
        "method": "spend-based",
        "gas_basis": "CO2e",
    }


def fake_convert(amount, from_currency, to_currency, on):
    rate = Decimal("0.75")
    return ok(
        {
            "from_currency": from_currency.upper(),
            "to_currency": to_currency,
            "rate": str(rate),
            "rate_date": on.isoformat(),
            "converted_amount": str(amount * rate),
            "provider": "ECB via Frankfurter",
        },
        "converted",
    )


def scope3(sgd="1000"):
    line = spend_activity("soybeans", Decimal(sgd), "SGD", date(2025, 3, 3), convert=fake_convert)
    assert line.status == "ok"
    return calculate_emissions(pairs=[{"activity": line.data["activity"], "factor": epa_factor()}])


def test_the_spend_becomes_us_dollars_in_python_and_the_derivation_says_how():
    line = spend_activity(
        "soybeans", Decimal("1000"), "SGD", date(2025, 3, 3), convert=fake_convert
    )
    assert Decimal(line.data["activity"]["amount"]) == Decimal("750.00")
    assert "x 0.75" in line.data["activity"]["derivation"]
    assert "ECB via Frankfurter" in line.data["activity"]["derivation"]


def test_a_failed_conversion_is_passed_back_not_papered_over():
    from carbon_r.tools.base import no_results

    line = spend_activity(
        "x", Decimal("1"), "SGD", date(2025, 3, 3), convert=lambda *a: no_results("no rate")
    )
    assert line.status == "no_results"


def test_spend_times_the_epa_factor_is_computed_in_python_with_inputs_returned():
    result = scope3("1000")
    assert result.status == "ok"
    assert result.data["kg_co2e"] == "399.000"  # 750 USD x 0.532
    line = result.data["lines"][0]
    assert line["scope"] == 3 and line["method"] == "spend-based"
    assert line["factor"]["jurisdiction"] == "US"
    assert "750" in line["derivation"] and "0.532" in line["derivation"]


def test_a_spend_result_raises_the_indicative_and_dollar_year_flags():
    flags = scope3().data["disclosures"]
    assert flags["spend_based"] and flags["dollar_year_unadjusted"]
    assert flags["non_singapore_factor"] and flags["not_assured"]


def test_a_spend_amount_cannot_be_priced_with_a_per_kwh_factor():
    line = spend_activity("x", Decimal("10"), "USD", date(2025, 3, 3), convert=fake_convert)
    pair = {"activity": line.data["activity"], "factor": epa_factor() | {"unit": "kg CO2 / kWh"}}
    assert calculate_emissions(pairs=[pair]).status == "error"


def test_the_allocation_is_the_exact_total_times_the_share():
    calc = scope3("1000").data
    result = allocate_scope3(
        calc,
        contract_revenue_sgd=Decimal("25000"),
        total_revenue_sgd=Decimal("100000"),
        share_source="test",
    )
    assert result.status == "ok"
    assert result.data["allocated_kg_co2e"] == "99.750"  # 399 x 0.25
    assert "spend_based" in result.data["inherits"]


def test_a_scope_1_and_2_figure_cannot_be_allocated_as_scope_3():
    result = allocate_scope3(
        {"scopes": [1, 2], "kg_co2e_exact": "1", "kg_co2e": "1", "disclosures": {}},
        contract_revenue_sgd=Decimal("1"),
        total_revenue_sgd=Decimal("2"),
        share_source="test",
    )
    assert result.status == "error"
