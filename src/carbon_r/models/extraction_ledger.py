"""What a vision model read off a purchase ledger, and the rows it implies.

The same two-stage shape as every other kind - printed strings in, typed values and a list of
problems out - with two differences that are the point of this document kind:

    **A ledger yields ROWS, not activities.**

An electricity bill's reading ends in a quantity a factor applies to. A ledger row is a
description, an amount and a date, and which factor applies is not known until the row has
been categorised (`match_spend_item`), which is a separate, checked step that may put the row
back to the user. So `activities_for_ledger` returns nothing, on purpose, and the rows travel
in the normalised reading for the agent to pass on one by one.

    **Not every printed line is a purchase.**

A ledger prints a total per currency at the foot, and some layouts print a month heading above
each group. Neither is spend; counting a total as a purchase would double the figure. Deciding
which printed lines are purchases is transcription, so the model does it; adding the amounts up
is not, so it never does. The page's own totals are read separately, and `check_consistency`
compares them with the sum of the rows Python typed, which is how a row the model skipped or
invented shows up.
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from carbon_r.models.activity import Activity
from carbon_r.models.parsing import (
    ConsistencyFlag,
    FieldProblem,
    comparer,
    is_blank_dash,
    parse_date,
    parse_decimal,
    taker,
    text_of,
)
from carbon_r.money import round2

# What a printed currency means. Anything else is a problem, not a guess: converting an amount
# at the wrong currency's rate is a wrong figure that looks right.
CURRENCY_CODES = {"SGD": "SGD", "S$": "SGD", "USD": "USD", "US$": "USD"}


class PrintedLedgerRow(BaseModel):
    """One purchase row, exactly as printed. Strings only."""

    model_config = ConfigDict(extra="forbid")

    reference: str | None = Field(description="The row's invoice reference, as printed")
    date: str | None = Field(description="The row's date, in the page's format")
    description: str | None = Field(description="What was bought, as printed")
    currency: str | None = Field(
        description=(
            "The currency printed for THIS row: a code or symbol in a currency column, or "
            "the symbol printed beside the amount (S$, US$). Null if none is printed"
        )
    )
    amount: str | None = Field(
        description="The row's amount as printed, with any currency symbol that is attached"
    )


class PrintedCurrencyTotal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str | None = Field(description="The currency the total is stated in, as printed")
    amount: str | None = Field(description="The total as printed")


class ExtractedPurchaseLedger(BaseModel):
    """What a vision model read off one purchase ledger. Printed strings only."""

    model_config = ConfigDict(extra="forbid")

    business_name: str | None = Field(description="The business the ledger belongs to")
    period_start: str | None = Field(description="Start of the ledger period, page's format")
    period_end: str | None = Field(description="End of the ledger period, page's format")

    rows: list[PrintedLedgerRow] = Field(
        description=(
            "One entry per PURCHASE row, in the order printed. Do NOT include a month "
            "heading, a total, or any line that is not a single purchase. Never add amounts "
            "together. If the page has no purchase rows, return an empty list."
        )
    )
    printed_totals: list[PrintedCurrencyTotal] = Field(
        description=(
            "Each total the page prints at the foot, one per currency, as printed. Do not "
            "work a total out; if the page prints none, return an empty list."
        )
    )

    notes: str | None = Field(description="Anything ambiguous or unreadable; null if nothing")

    def is_empty(self) -> bool:
        scalars = all(
            value is None or not str(value).strip()
            for name, value in self.model_dump().items()
            if name not in ("notes", "rows", "printed_totals")
        )
        return scalars and not self.rows and not self.printed_totals


class LedgerPurchase(BaseModel):
    """One purchase, typed. The currency is a code, the amount exact."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reference: str | None = None
    spent_on: date
    description: str = Field(min_length=1)
    currency: str
    amount: Decimal


class NormalisedPurchaseLedger(BaseModel):
    """The typed counterpart of a ledger reading. No arithmetic validator, by design."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    business_name: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    rows: list[LedgerPurchase] = Field(default_factory=list)
    printed_totals: dict[str, Decimal] = Field(default_factory=dict)


# A line starting with one of these is a summary, not a purchase.
_SUMMARY_LABELS = ("total", "subtotal", "sub-total", "balance", "grand total")


def currency_code(printed_currency: str | None, printed_amount: str | None) -> str:
    """The ISO code for a row, from its currency cell or the symbol on its amount.

    Raises ValueError when neither names a currency this project converts. A bare `$` is
    ambiguous on a Singapore document (S$ or US$), so it is a problem and not a guess.
    """
    for printed in (printed_currency, printed_amount):
        if printed is None:
            continue
        text = printed.strip().upper()
        for token in sorted(CURRENCY_CODES, key=len, reverse=True):
            if text.startswith(token):
                return CURRENCY_CODES[token]
        if text and printed is printed_currency:
            raise ValueError(f"{printed!r} is not a currency this project converts")
    raise ValueError("no currency is printed for the row")


def _take_rows(
    extracted: ExtractedPurchaseLedger,
    values: dict[str, object],
    problems: list[FieldProblem],
) -> None:
    """Type each purchase row. A row that cannot be typed is one problem and is left OUT,
    with the others still reported, so the agent can say "I read 8 of the 9 rows"."""
    rows: list[LedgerPurchase] = []
    for index, printed in enumerate(extracted.rows, start=1):
        description = (printed.description or "").strip()
        label = description.lower()
        if any(label.startswith(s) for s in _SUMMARY_LABELS):
            continue
        # A month heading carries no amount, date or reference: faithful reading, not a row.
        if not (printed.amount or "").strip() and not printed.date and not printed.reference:
            continue
        if is_blank_dash(printed.amount):
            continue
        field = f"rows[{index}]"
        try:
            if not description:
                raise ValueError("the row has no description")
            if printed.amount is None or not printed.amount.strip():
                raise ValueError("the row has no readable amount")
            if printed.date is None or not printed.date.strip():
                raise ValueError("the row has no readable date")
            rows.append(
                LedgerPurchase(
                    reference=text_of(printed.reference) if printed.reference else None,
                    spent_on=parse_date(printed.date),
                    description=description,
                    currency=currency_code(printed.currency, printed.amount),
                    amount=parse_decimal(printed.amount),
                )
            )
        except (ValueError, ArithmeticError) as exc:
            problems.append(
                FieldProblem(
                    field=field,
                    printed=" | ".join(
                        str(p) for p in (printed.date, printed.description, printed.amount) if p
                    )
                    or None,
                    reason=str(exc),
                )
            )
    values["rows"] = rows


def _take_totals(
    extracted: ExtractedPurchaseLedger,
    values: dict[str, object],
    problems: list[FieldProblem],
) -> None:
    totals: dict[str, Decimal] = {}
    for index, printed in enumerate(extracted.printed_totals, start=1):
        try:
            code = currency_code(printed.currency, printed.amount)
            totals[code] = parse_decimal(printed.amount or "")
        except (ValueError, ArithmeticError) as exc:
            problems.append(
                FieldProblem(
                    field=f"printed_totals[{index}]",
                    printed=f"{printed.currency} {printed.amount}",
                    reason=str(exc),
                )
            )
    values["printed_totals"] = totals


def normalise_ledger(
    extracted: ExtractedPurchaseLedger,
) -> tuple[NormalisedPurchaseLedger | None, list[FieldProblem]]:
    """Turn printed strings into typed values. Plain Python; no model involved."""
    if extracted.is_empty():
        return None, [
            FieldProblem(field="(document)", printed=None, reason="No field was read from the page")
        ]

    problems: list[FieldProblem] = []
    values: dict[str, object] = {}
    take = taker(extracted, values, problems)
    take("business_name", "business_name", text_of)
    for field in ("period_start", "period_end"):
        take(field, field, parse_date)
    _take_rows(extracted, values, problems)
    _take_totals(extracted, values, problems)
    return NormalisedPurchaseLedger(**values), problems


def activities_for_ledger(ledger: NormalisedPurchaseLedger) -> list[Activity]:
    """None, deliberately: a row is not an activity until it has been categorised."""
    return []


def check_consistency_ledger(ledger: NormalisedPurchaseLedger) -> list[ConsistencyFlag]:
    """The page's own per-currency totals against the sum of the rows as read.

    A row the model skipped, invented or misread makes the two disagree, which is the only
    signal a reader has that the list of rows is incomplete.
    """
    flags: list[ConsistencyFlag] = []
    compare = comparer(flags)
    for currency, printed in sorted(ledger.printed_totals.items()):
        compare(
            f"total {currency} = sum of the {currency} rows",
            round2(sum((r.amount for r in ledger.rows if r.currency == currency), Decimal(0))),
            printed,
            ("rows", "printed_totals"),
        )
    return flags


def describe_found(ledger: NormalisedPurchaseLedger) -> str:
    """For the tool message: what a ledger reading found, since it holds no activity."""
    return (
        f"found {len(ledger.rows)} purchase row(s) that still need categorising with "
        "match_spend_item"
    )


__all__ = [
    "CURRENCY_CODES",
    "ExtractedPurchaseLedger",
    "LedgerPurchase",
    "NormalisedPurchaseLedger",
    "PrintedCurrencyTotal",
    "PrintedLedgerRow",
    "activities_for_ledger",
    "check_consistency_ledger",
    "currency_code",
    "describe_found",
    "normalise_ledger",
]
