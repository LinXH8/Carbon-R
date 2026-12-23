"""Saving a report: one `reports` row and one `report_items` row per line (migration 0014).

`build_report` (tools/report.py) is pure and does the arithmetic; `save_report` only writes
what it produced. Like `spend_log`, a failed write never changes the answer: it comes back
as a `ToolResult` error, and the caller still has the report it built to show and export.
The row holds a snapshot of each line, so nothing here recomputes a figure.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from carbon_r.db import DatabaseNotConfiguredError, connect
from carbon_r.tools.base import ToolResult, error, ok

INSERT_REPORT = """
insert into reports (
    session_id, company_name, period_start, period_end,
    total_kg_co2e, kg_co2e_by_scope, disclosures, tax_note
) values (
    %(session_id)s, %(company_name)s, %(period_start)s, %(period_end)s,
    %(total_kg_co2e)s, %(kg_co2e_by_scope)s, %(disclosures)s, %(tax_note)s
)
returning id
"""

INSERT_ITEM = """
insert into report_items (
    report_id, line_no, scope, method, kg_co2e, kg_co2e_exact, derivation,
    calculation_ref, document_id, document_name, source_page, activity,
    factor, factor_category, factor_unit, factor_year, spend_item_id
) values (
    %(report_id)s, %(line_no)s, %(scope)s, %(method)s, %(kg_co2e)s, %(kg_co2e_exact)s,
    %(derivation)s, %(calculation_ref)s, %(document_id)s, %(document_name)s,
    %(source_page)s, %(activity)s, %(factor)s, %(factor_category)s, %(factor_unit)s,
    %(factor_year)s, %(spend_item_id)s
)
"""


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def build_rows(session_id: str, report: dict[str, Any]) -> tuple[dict, list[dict]]:
    """The `reports` row and the `report_items` rows (without `report_id`). Pure."""
    head = {
        "session_id": session_id,
        "company_name": report.get("company_name"),
        "period_start": _date(report.get("period_start")),
        "period_end": _date(report.get("period_end")),
        "total_kg_co2e": Decimal(report["total_kg_co2e"]),
        "kg_co2e_by_scope": Jsonb(report["kg_co2e_by_scope"]),
        "disclosures": Jsonb(report["disclosures"]),
        "tax_note": Jsonb(report["tax_note"]) if report.get("tax_note") else None,
    }
    items = [
        {
            "line_no": item["line_no"],
            "scope": item["scope"],
            "method": item["method"],
            "kg_co2e": Decimal(item["kg_co2e"]),
            "kg_co2e_exact": Decimal(item["kg_co2e_exact"]),
            "derivation": item["derivation"],
            "calculation_ref": item["calculation_ref"],
            "document_id": item["document_id"],
            "document_name": item["document_name"],
            "source_page": item["source_page"],
            "activity": Jsonb(item["activity"]),
            "factor": Jsonb(item["factor"]),
            "factor_category": item["factor_category"],
            "factor_unit": item["factor_unit"],
            "factor_year": item["factor_year"],
            "spend_item_id": item["spend_item_id"],
        }
        for item in report["items"]
    ]
    return head, items


def save_report(session_id: str, report: dict[str, Any]) -> ToolResult:
    """Write the report and its items in one transaction. Never raises."""
    head, items = build_rows(session_id, report)
    try:
        with connect() as conn:
            (report_id,) = conn.execute(INSERT_REPORT, head).fetchone()
            for item in items:
                conn.execute(INSERT_ITEM, item | {"report_id": report_id})
    except (DatabaseNotConfiguredError, psycopg.Error) as exc:
        return error(f"The report was not saved: {exc}")
    return ok({"report_id": report_id}, f"Saved report {report_id} with {len(items)} line(s).")


__all__ = ["build_rows", "save_report"]
