"""A spend line as an `Activity`: description, amount and date in, US dollars out.

Spend-based Scope 3 multiplies dollars by a factor per dollar, so before `calculate_emissions`
can run, a spend in another currency has to become US dollars. That conversion is
`convert_currency` (Python, `Decimal`), never the model, and this module wraps it so the
result is an `Activity` whose `derivation` records the original amount, the rate, the rate's
date and its source. The model passes the amount, currency and date it read; it never passes
a US-dollar figure.

The `Activity` has no `factor_year`: the EPA factor is for 2022 whatever year the money was
spent, and the mismatch is disclosed (`dollar_year_unadjusted`) rather than enforced as a
lookup year.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

from carbon_r.models.activity import Activity
from carbon_r.tools.base import ToolResult, error, ok
from carbon_r.tools.currency import convert_currency

Convert = Callable[[Decimal, str, str, date], ToolResult]


def spend_activity(
    description: str,
    amount: Decimal,
    currency: str,
    spent_on: date,
    *,
    convert: Convert | None = None,
) -> ToolResult:
    """The spend as a US-dollar `Activity`, with its conversion, or the conversion's refusal."""
    if not description.strip():
        return error("Cannot build a spend line: the description is empty.")
    if amount < 0:
        return error("A spend amount cannot be negative.")

    converted = (convert or convert_currency)(amount, currency, "USD", spent_on)
    if converted.status != "ok":
        return converted
    fx = converted.data
    usd = Decimal(fx["converted_amount"])

    if fx["from_currency"] == "USD":
        derivation = f"{amount} USD spent on {spent_on.isoformat()} (already US dollars)"
    else:
        derivation = (
            f"{amount} {fx['from_currency']} spent on {spent_on.isoformat()} x {fx['rate']} "
            f"({fx['provider']}, rate dated {fx['rate_date']}) = {usd} USD"
        )
    activity = Activity(
        kind="purchased_goods_services",
        amount=usd,
        unit="USD",
        source_field=f"spend: {description}",
        derivation=derivation,
    )
    return ok(
        {
            "description": description,
            "activity": activity.model_dump(mode="json"),
            "fx": fx,
            "spent_on": spent_on.isoformat(),
        },
        f"{description}: {derivation}.",
    )


__all__ = ["spend_activity"]
