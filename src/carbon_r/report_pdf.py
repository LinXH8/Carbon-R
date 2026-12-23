"""The report as a PDF a user can send on: every line with its source (rule 2).

Rendered from the report dict `build_report` produced, never from a reply: the figures are
the ones Python summed, and the words around them are fixed here. WeasyPrint is imported
inside `render_pdf`, so importing this module (and `report_html`, which the tests use) needs
no native libraries. On macOS, WeasyPrint needs `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`.
"""

from __future__ import annotations

from decimal import Decimal
from html import escape
from typing import Any

from carbon_r.agent.prompt import render_disclosures
from carbon_r.tools.report import factor_label, join_source

CSS = """
@page { size: A4; margin: 16mm 14mm; }
body { font-family: Helvetica, Arial, sans-serif; font-size: 9.5pt; color: #1b1b1b; }
h1 { font-size: 17pt; margin: 0 0 2mm; }
h2 { font-size: 11.5pt; margin: 6mm 0 2mm; }
.muted { color: #555; }
table { width: 100%; border-collapse: collapse; margin-top: 2mm; }
th, td {
  text-align: left; vertical-align: top; padding: 1.6mm 2mm; border-bottom: 0.4pt solid #bbb;
}
th { font-size: 8.5pt; color: #444; }
td.num, th.num { text-align: right; white-space: nowrap; }
.line { page-break-inside: avoid; margin-top: 3mm; }
.derivation { font-family: Menlo, Courier, monospace; font-size: 8.5pt; }
ul { margin: 1mm 0 0 5mm; padding: 0; }
"""


def _kg(value: Any) -> str:
    """A kg figure with thousands separators, for a reader; the digits are the report's."""
    return f"{Decimal(str(value)):,}"


def _e(value: Any) -> str:
    return escape("" if value is None else str(value))


def _line_html(item: dict) -> str:
    factor = item["factor"]
    source = _e(item["document_name"] or "not an uploaded document")
    if item["source_page"]:
        source += f", page {item['source_page']}"
    if item.get("spend_item_id"):
        source += f" (spend item {item['spend_item_id']})"
    year = factor["year_used"]
    if factor.get("substituted"):
        year = f"{year} (asked for {factor['year_requested']})"
    source_text = (
        join_source(str(factor["source_document"]), factor.get("source_page"))
        if factor.get("source_page")
        else f"{factor['source_document']}; no page (spreadsheet)"
    )
    rows = [
        ("Quantity from", source),
        ("Factor", f"{_e(factor['factor'])} {_e(factor['unit'])} ({_e(factor_label(factor))})"),
        ("Publisher, year", f"{_e(factor['publisher'])}, {_e(year)}"),
        ("Factor source", _e(source_text)),
        (
            "Method",
            f"{_e(item['method'])}, {_e(factor.get('gas_basis'))}; "
            f"{_e(factor['jurisdiction'])} factor",
        ),
    ]
    body = "".join(f"<tr><th>{label}</th><td>{value}</td></tr>" for label, value in rows)
    return f"""
<div class="line">
  <strong>Line {item["line_no"]}: Scope {item["scope"]}, {_kg(item["kg_co2e"])} kg CO2e</strong>
  <div class="derivation">{_e(item["derivation"])}</div>
  <table>{body}</table>
</div>"""


def report_html(report: dict[str, Any]) -> str:
    """The report page as HTML. Pure; every value is escaped."""
    title = _e(report.get("company_name") or "Emissions report")
    period = ""
    if report.get("period_start") or report.get("period_end"):
        period = f"{_e(report.get('period_start') or '?')} to {_e(report.get('period_end') or '?')}"
    scope_rows = "".join(
        f"<tr><td>Scope {_e(scope)}</td><td class='num'>{_kg(kg)} kg CO2e</td></tr>"
        for scope, kg in report["kg_co2e_by_scope"].items()
    )
    disclosures = report.get("required_disclosures") or render_disclosures(report["disclosures"])
    notes = "".join(f"<li>{_e(sentence)}</li>" for sentence in disclosures)
    tax = report.get("tax_note") or {}
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{title}</title><style>{CSS}</style></head><body>
<h1>{title}</h1>
<div class="muted">{period}</div>
<h2>Total</h2>
<table>
  {scope_rows}
  <tr><th>All scopes</th><th class="num">{_kg(report["total_kg_co2e"])} kg CO2e
    ({_e(report["total_tonnes_co2e"])} t)</th></tr>
</table>
<h2>Carbon tax</h2>
<p>{_e(tax.get("text"))}</p>
<p class="muted">Source: {_e(tax.get("source"))}</p>
<h2>Read this with the figures</h2>
<ul>{notes}</ul>
<h2>Lines</h2>
{"".join(_line_html(item) for item in report["items"])}
</body></html>"""


def render_pdf(report: dict[str, Any]) -> bytes:
    """The report as PDF bytes."""
    from weasyprint import HTML

    return HTML(string=report_html(report)).write_pdf()


__all__ = ["render_pdf", "report_html"]
