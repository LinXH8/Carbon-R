"""Saving a report to the real database (migration 0014), and removing it again.

Skips without DATABASE_URL, like the other database-backed tests. The row is written under
a session id that no real session uses and deleted in `finally`; `report_items` go with it
(on delete cascade).
"""

from datetime import date
from decimal import Decimal

import pytest

from carbon_r.config import get_settings
from carbon_r.db import connect
from carbon_r.models.activity import Activity
from carbon_r.models.factors import FactorCitation
from carbon_r.report_log import save_report
from carbon_r.tools.calculate import calculate_emissions
from carbon_r.tools.report import build_report

pytestmark = pytest.mark.skipif(
    not get_settings().database_configured, reason="DATABASE_URL not configured"
)

SESSION = "sess_test_report_db"


def _report() -> dict:
    with connect() as conn:
        row = conn.execute(
            "select factor, source_document, source_url, publisher from emission_factors "
            "where category = 'electricity_grid_sg' and unit = 'kg CO2 / kWh' and year = 2024"
        ).fetchone()
    assert row is not None, "the 2024 grid factor is not loaded"
    factor = FactorCitation(
        category="electricity_grid_sg",
        factor=row[0],
        unit="kg CO2 / kWh",
        year_requested=2024,
        year_used=2024,
        publisher=row[3],
        source_document=row[1],
        source_url=row[2],
        retrieved_at=date(2026, 10, 15),
        scope=2,
        method="location-based",
        gas_basis="CO2",
        verified=True,
    )
    activity = Activity(kind="electricity", amount=Decimal("1000"), unit="kWh", source_field="t")
    data = calculate_emissions(pairs=[{"activity": activity, "factor": factor}]).data
    calc = data | {"document_ids": ["doc_1"], "activity_refs": ["act_1"]}
    return build_report(
        {"calc_1": calc},
        activity_documents={"act_1": "doc_1"},
        document_names={"doc_1": "bill.pdf"},
        company_name="Test Co",
        period_start="2025-01-01",
        period_end="2025-12-31",
    ).data


def test_a_saved_report_has_a_row_and_one_item_per_line_with_its_citation():
    report = _report()
    result = save_report(SESSION, report)
    assert result.status == "ok", result.message
    report_id = result.data["report_id"]
    try:
        with connect() as conn:
            head = conn.execute(
                "select company_name, total_kg_co2e, kg_co2e_by_scope from reports where id = %s",
                (report_id,),
            ).fetchone()
            items = conn.execute(
                "select line_no, scope, kg_co2e, document_name, source_page, factor_category, "
                "factor_year, factor ->> 'publisher' from report_items where report_id = %s",
                (report_id,),
            ).fetchall()
        assert head[0] == "Test Co"
        assert head[1] == Decimal(report["total_kg_co2e"])
        assert head[2] == report["kg_co2e_by_scope"]
        assert len(items) == 1
        line_no, scope, kg, doc, page, category, year, publisher = items[0]
        assert (line_no, scope, doc, page) == (1, 2, "bill.pdf", 1)
        assert kg == Decimal(report["items"][0]["kg_co2e"])
        assert (category, year) == ("electricity_grid_sg", 2024) and publisher
    finally:
        with connect() as conn:
            conn.execute("delete from reports where id = %s", (report_id,))
            left = conn.execute(
                "select count(*) from report_items where report_id = %s", (report_id,)
            ).fetchone()[0]
    assert left == 0  # items went with the report


def test_a_line_pointing_at_a_factor_row_that_does_not_exist_is_refused():
    report = _report()
    report["items"][0]["factor_year"] = 1999
    result = save_report(SESSION, report)
    assert result.status == "error"
    with connect() as conn:
        count = conn.execute("select count(*) from reports where session_id = %s", (SESSION,))
        assert count.fetchone()[0] == 0  # the head was rolled back with the failed line
