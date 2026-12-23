"""`draft_questionnaire` against a report built by hand-checked figures.

139,600 kWh x 0.402 = 56,119.2 kg (Scope 2) and 100 litres x 2.66155 = 266.155 kg (Scope 1);
the Scope 3 case is a spend line of 1,000 USD x 0.4 = 400 kg. Peer figures in these tests are
invented ("Example Bank A", 12.5): not any company's, and not borrowed from a real report.
"""

import json
from datetime import date
from decimal import Decimal

from carbon_r.agent.audit import audit_figures
from carbon_r.models.activity import Activity
from carbon_r.models.factors import FactorCitation
from carbon_r.tools.calculate import calculate_emissions
from carbon_r.tools.questionnaire import QUESTIONS, draft_questionnaire, peer_lines
from carbon_r.tools.report import build_report


def _factor(**kw) -> FactorCitation:
    base = {
        "category": "fuel_diesel",
        "factor": Decimal("2.66155"),
        "unit": "kg CO2e / litres",
        "year_requested": 2026,
        "year_used": 2026,
        "publisher": "Test Publisher",
        "source_document": "Test factors 2026",
        "source_url": "https://example.test/f",
        "source_page": "row 1",
        "retrieved_at": date(2026, 10, 18),
        "jurisdiction": "UK",
        "verified": True,
        "scope": 1,
        "method": "combustion",
        "gas_basis": "CO2e",
    }
    return FactorCitation(**{**base, **kw})


def _report(*pairs, refs=None) -> dict:
    calcs = {}
    for n, (activity, factor) in enumerate(pairs, start=1):
        data = calculate_emissions(pairs=[{"activity": activity, "factor": factor}]).data
        calcs[f"calc_{n}"] = data | {
            "document_ids": [f"doc_{n}"],
            "activity_refs": [f"act_{n}"],
        }
    docs = {f"act_{n}": f"doc_{n}" for n in range(1, len(pairs) + 1)}
    report = build_report(calcs, activity_documents=docs).data
    return report | {"required_disclosures": ["Not assured."]}


DIESEL = (
    Activity(kind="diesel", amount=Decimal("100"), unit="litres", source_field="t"),
    _factor(),
)
ELEC = (
    Activity(kind="electricity", amount=Decimal("139600"), unit="kWh", source_field="t"),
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
SPEND = (
    Activity(kind="purchased_goods_services", amount=Decimal("1000"), unit="USD", source_field="t"),
    _factor(
        category="naics_test",
        factor=Decimal("0.4"),
        unit="kg CO2e/2022 USD, purchaser price",
        jurisdiction="US",
        scope=3,
        method="spend-based",
    ),
)


def answers(report, peers=()):
    result = draft_questionnaire(report, peers)
    assert result.status == "ok"
    return {a["question_id"]: a for a in result.data["answers"]}


def test_every_question_gets_an_answer_in_order():
    result = draft_questionnaire(_report(DIESEL, ELEC, SPEND))
    assert [a["question_id"] for a in result.data["answers"]] == [q.id for q in QUESTIONS]


def test_scope_figures_come_from_the_report_with_the_lines_they_rest_on():
    got = answers(_report(DIESEL, ELEC, SPEND))
    assert got["scope1"]["status"] == "answered"
    assert "266.155 kg CO2e (0.266 t)" in got["scope1"]["answer"]
    assert got["scope1"]["report_lines"] == [1]
    assert "56,119.200 kg CO2e (56.119 t)" in got["scope2"]["answer"]  # thousands grouped
    assert got["scope2"]["report_lines"] == [2]
    assert "400.000 kg CO2e" in got["scope3"]["answer"]
    assert "indicative, with high uncertainty" in got["scope3"]["answer"]


def test_a_missing_scope_is_needs_input_and_never_zero():
    got = answers(_report(ELEC))
    assert got["scope1"]["status"] == "needs_input"
    assert "not the same as zero" in got["scope1"]["answer"]
    assert got["scope1"]["report_lines"] == []
    assert got["scope3"]["status"] == "needs_input"


def test_target_and_assurance_are_the_users_to_state():
    got = answers(_report(ELEC))
    assert got["target"]["status"] == "needs_input"
    assert got["assurance"]["status"] == "needs_input"
    assert "not independently assured" in got["assurance"]["answer"]


def test_method_names_each_factor_with_publisher_and_year_and_flags_non_singapore():
    got = answers(_report(DIESEL, ELEC))
    text = got["method"]["answer"]
    assert "Singapore grid electricity (EMA, 2026)" in text
    assert "diesel (Test Publisher, 2026)" in text
    assert "not Singapore" in text and "UK" in text
    assert got["method"]["report_lines"] == [1, 2]


def test_the_carbon_tax_answer_is_the_reports_threshold_note():
    got = answers(_report(DIESEL, ELEC))
    assert "does not apply" in got["carbon_tax"]["answer"]
    assert "Carbon Pricing Act 2018" in got["carbon_tax"]["answer"]


def test_without_a_peer_lookup_the_peer_question_needs_input_and_ranks_nobody():
    got = answers(_report(ELEC))
    assert got["peers"]["status"] == "needs_input"
    assert got["peers"]["peer_examples"] == []
    assert "does not rank" in got["peers"]["answer"]


PEER_PAYLOAD = {
    "tool": "lookup_peer_disclosure",
    "status": "ok",
    "data": {
        "figures": [
            {
                "company": "Example Bank A",
                "row_label": "Total Scope 1",
                "column_header": "FY2025",
                "figure_printed": "12.5",
                "unit": "tCO2e",
                "citation": "Example Bank A Report 2025, p. 7",
                "caveat_printed": None,
            }
        ]
    },
}


def test_peer_examples_are_quoted_as_printed_with_their_citation():
    got = answers(_report(ELEC), [PEER_PAYLOAD, PEER_PAYLOAD])
    assert got["peers"]["status"] == "answered"
    assert got["peers"]["peer_examples"] == [
        "Example Bank A, Total Scope 1 [FY2025]: 12.5 tCO2e (Example Bank A Report 2025, p. 7)"
    ]
    assert "not directly comparable" in got["peers"]["answer"]


def test_a_failed_peer_lookup_contributes_nothing():
    assert peer_lines([{**PEER_PAYLOAD, "status": "no_results"}]) == []


def test_no_report_is_no_results():
    assert draft_questionnaire(None).status == "no_results"
    assert draft_questionnaire({"items": []}).status == "no_results"


def test_the_summary_counts_what_needs_input():
    result = draft_questionnaire(_report(ELEC))
    assert result.data["needs_input"] == ["scope1", "scope3", "assurance", "target", "peers"]
    assert "3 of 8 questions drafted" in result.message
    assert "5 need your input" in result.message


# --- the audit still holds ---------------------------------------------------------


def test_a_figure_quoted_from_a_draft_passes_the_audit_and_an_invented_one_does_not():
    result = draft_questionnaire(_report(ELEC))
    payloads = [
        {
            "tool": "draft_questionnaire",
            "status": result.status,
            "message": result.message,
            "data": result.data,
        }
    ]
    assert audit_figures("Your Scope 2 was 56119.200 kg CO2e.", payloads) == []
    assert audit_figures("Your Scope 2 was 61234 kg CO2e.", payloads) == ["61234"]


def test_the_tool_takes_no_arguments_and_needs_a_report_first(toolkit):
    assert toolkit.dispatch("draft_questionnaire", json.dumps({"scope2_kg": "1"})).status == "error"
    assert toolkit.dispatch("draft_questionnaire", "{}").status == "no_results"


def test_no_answer_prints_a_database_key():
    """A category such as `fuel_diesel` is a lookup key; a customer reads the name instead."""
    for answer in answers(_report(DIESEL, ELEC, SPEND)).values():
        for word in answer["answer"].split():
            assert "_" not in word, (answer["question_id"], word)
