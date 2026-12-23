"""`build_report` - a saved, line-by-line supplier emissions report.

Python only (rule 1). The report is assembled from calculations the session already holds
(`calc_N`, each produced by `calculate_emissions`); this module sums them, never re-derives
a factor and never accepts a number from the model. Every item is a snapshot of one
calculation line with the inputs it used, so a figure can be re-derived by hand after the
session is gone (rule 2): the quantity and where it was read, the factor with publisher,
year, source document and page.

Totals are summed from each line's exact product, as `calculate_emissions` does, so a
report total can never disagree with the sum of its lines in the last place.

The carbon-tax note is a threshold test, not a cost estimate. Singapore's carbon tax
applies to facilities that emit 25,000 tCO2e or more a year in DIRECT emissions (Scope 1);
S$45 per tonne for 2026. Both are read from the Carbon Pricing Act 2018 and recorded in
docs/SOURCES.md section 5. Scope 2 is not taxed under the Act. A small business is almost
always far below the threshold, so the note says that and shows no cost; only if the Scope 1
total reaches the threshold does it show tonnes at the rate, labelled indicative because
the threshold is tested per facility and a company total may span several.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from carbon_r.tools.base import ToolResult, error, no_results, ok
from carbon_r.tools.calculate import KG_PLACES, TONNE_PLACES

# Tonnes in the tax note are for a person to read, not to be summed.
NOTE_TONNE_PLACES = Decimal("0.001")
NOTE_SGD_PLACES = Decimal(1) / 100

# Carbon Pricing Act 2018: Second Schedule (threshold) and Third Schedule (rate, 2026).
# Re-read from the statute 21 Dec 2026; docs/SOURCES.md section 5.
CARBON_TAX_THRESHOLD_TONNES = Decimal(25000)
CARBON_TAX_RATE_SGD_PER_TONNE = Decimal(45)
CARBON_TAX_RATE_YEAR = 2026
CARBON_TAX_SOURCE = (
    "Carbon Pricing Act 2018, Second and Third Schedules (Singapore Statutes Online)"
)

# What a person calls each factor category. The category is a database key; a customer reading
# a report or a questionnaire should see the name, never the key.
FACTOR_NAMES = {
    "electricity_grid_sg": "Singapore grid electricity",
    "fuel_diesel": "diesel",
    "fuel_lpg": "LPG",
    "fuel_petrol": "petrol",
}


def factor_label(factor: Mapping[str, Any]) -> str:
    """A factor's name for a reader. A spend category (a NAICS code) takes the title its notes
    begin with ("Flour Milling. Spend-based factor ..."); anything else loses its underscores."""
    category = str(factor.get("category") or "")
    if category in FACTOR_NAMES:
        return FACTOR_NAMES[category]
    title = str(factor.get("notes") or "").split(". ")[0].strip()
    if category.startswith("naics_") and title and len(title) <= 80:
        return title
    return category.replace("_", " ")


def join_source(document: str, page: str | None) -> str:
    """A factor's source document with the page or table it came from, saying each once.

    The page often begins by repeating the end of the document's name ("... sheet 'Fuels'" and
    "sheet 'Fuels', row 35, column D"); printing both side by side reads as a stutter."""
    if not page or page in document:
        return document
    head, separator, rest = page.partition(", ")
    if separator and document.endswith(head):
        return f"{document}, {rest}"
    return f"{document}; {page}"


# Uploaded documents are read as one page (`extract_from_document`), so the page a
# quantity came from is the first and only page of that document.
UPLOADED_DOCUMENT_PAGE = 1


def carbon_tax_note(scope1_kg: Decimal) -> dict[str, Any]:
    """Does the Scope 1 total reach the facility threshold? Pure; a threshold test."""
    tonnes = scope1_kg / Decimal(1000)
    reaches = tonnes >= CARBON_TAX_THRESHOLD_TONNES
    shown = tonnes.quantize(NOTE_TONNE_PLACES, rounding=ROUND_HALF_UP)
    if reaches:
        cost = (tonnes * CARBON_TAX_RATE_SGD_PER_TONNE).quantize(NOTE_SGD_PLACES, ROUND_HALF_UP)
        text = (
            f"Direct (Scope 1) emissions of {shown:,} tCO2e reach the 25,000 tCO2e a year "
            f"threshold. The carbon tax is charged per facility on direct emissions at "
            f"S${CARBON_TAX_RATE_SGD_PER_TONNE} per tCO2e ({CARBON_TAX_RATE_YEAR}); "
            f"S${cost:,} is an indicative figure, not a tax bill."
        )
    else:
        cost = None
        text = (
            f"Direct (Scope 1) emissions of {shown:,} tCO2e are below the 25,000 tCO2e a "
            f"year threshold, so Singapore's carbon tax, which applies to direct emissions "
            f"of facilities at or above it, does not apply on these figures. Scope 2 "
            f"(electricity) is not taxed under the Act."
        )
    return {
        "scope1_tonnes_co2e": str(shown),
        "threshold_tonnes_co2e": str(CARBON_TAX_THRESHOLD_TONNES),
        "reaches_threshold": reaches,
        "rate_sgd_per_tonne": str(CARBON_TAX_RATE_SGD_PER_TONNE) if reaches else None,
        "rate_year": CARBON_TAX_RATE_YEAR if reaches else None,
        "indicative_tax_sgd": str(cost) if cost is not None else None,
        "source": CARBON_TAX_SOURCE,
        "text": text,
    }


def build_report(
    calculations: Mapping[str, dict],
    *,
    activity_documents: Mapping[str, str] | None = None,
    document_names: Mapping[str, str] | None = None,
    spend_item_ids: Mapping[str, int] | None = None,
    company_name: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
) -> ToolResult:
    """One report over the given calculations, `{calc_N: calculate_emissions data}`.

    `activity_documents` maps an activity handle to the document it was read from (a
    calculation lists its documents only as a set, so a line finds its own through its
    activity); `document_names` maps document_id to filename; `spend_item_ids` maps a line's
    activity handle to the `spend_items` row that categorised it, where there is one.
    """
    if not calculations:
        return no_results(
            "There are no calculations in this session to report on. Calculate emissions "
            "from at least one document first."
        )

    docs = activity_documents or {}
    names = document_names or {}
    spend_ids = spend_item_ids or {}
    items: list[dict[str, Any]] = []
    for calc_ref, calc in calculations.items():
        lines = calc.get("lines")
        if not lines:
            return error(f"Calculation {calc_ref!r} has no lines; a report cannot include it.")
        activity_refs = calc.get("activity_refs", [])
        for index, line in enumerate(lines):
            activity_ref = activity_refs[index] if index < len(activity_refs) else None
            document_id = docs.get(activity_ref) if activity_ref else None
            factor = line["factor"]
            items.append(
                {
                    "line_no": len(items) + 1,
                    "calculation_ref": calc_ref,
                    "scope": int(line["scope"]),
                    "method": line.get("method"),
                    "kg_co2e": line["kg_co2e"],
                    "kg_co2e_exact": line["kg_co2e_exact"],
                    "derivation": line["derivation"],
                    "document_id": document_id,
                    "document_name": names.get(document_id) if document_id else None,
                    "source_page": UPLOADED_DOCUMENT_PAGE if document_id else None,
                    "activity": line["activity"],
                    "factor": factor,
                    "factor_category": factor["category"],
                    "factor_unit": factor["unit"],
                    "factor_year": factor["year_used"],
                    "spend_item_id": spend_ids.get(activity_ref) if activity_ref else None,
                }
            )

    exact_total = sum((Decimal(i["kg_co2e_exact"]) for i in items), Decimal(0))
    by_scope_exact: dict[int, Decimal] = {}
    for item in items:
        by_scope_exact[item["scope"]] = by_scope_exact.get(item["scope"], Decimal(0)) + Decimal(
            item["kg_co2e_exact"]
        )

    by_scope = {
        str(scope): str(value.quantize(KG_PLACES, ROUND_HALF_UP))
        for scope, value in sorted(by_scope_exact.items())
    }
    total_kg = exact_total.quantize(KG_PLACES, ROUND_HALF_UP)
    scope1_exact = by_scope_exact.get(1, Decimal(0))

    # The disclosures any line asked for, kept together: a report is as qualified as the
    # most qualified calculation in it.
    flags: dict[str, bool] = {}
    for calc in calculations.values():
        for name, value in (calc.get("disclosures") or {}).items():
            flags[name] = flags.get(name, False) or bool(value)
    flags["not_assured"] = True

    data = {
        "company_name": company_name,
        "period_start": period_start,
        "period_end": period_end,
        "total_kg_co2e": str(total_kg),
        "total_tonnes_co2e": str(
            (exact_total / Decimal(1000)).quantize(TONNE_PLACES, ROUND_HALF_UP)
        ),
        "kg_co2e_by_scope": by_scope,
        "items": items,
        "disclosures": flags,
        "tax_note": carbon_tax_note(scope1_exact),
    }
    return ok(
        data,
        f"{len(items)} line(s) from {len(calculations)} calculation(s): "
        f"{total_kg:,} kg CO2e in total.",
    )


__all__ = [
    "CARBON_TAX_RATE_SGD_PER_TONNE",
    "CARBON_TAX_THRESHOLD_TONNES",
    "build_report",
    "carbon_tax_note",
]
