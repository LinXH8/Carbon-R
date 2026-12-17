"""`PurchaseLedger` - the ground-truth model for a synthetic purchase ledger.

An answer key, not an extraction result (CLAUDE.md rule 4): instances are produced by
`synthgen` alongside the document, from the hand-labelled spend key, never by reading a
document with a model.

What is different about this document kind:

    It has MANY activities, and none of them has an emission factor yet.

An electricity bill is one quantity with one known factor. A ledger is a list of purchases,
each in its own currency, and what each one is must be decided (`match_spend_item`) before a
factor can be fetched. So the key holds the rows exactly as printed - description, currency,
amount, date - and no category: the category is the *eval's* answer key
(`data/evals/spend_items.json`, hand-labelled), joined to a row by `item_id`.

Two decoys are deliberate and are **not purchases**:

    currency totals   a total per currency printed at the foot of the page
    month headings    on layouts that group rows by month

A reading that counted a total as a purchase would double the spend. The validator re-derives
every printed total from the rows so the key itself cannot disagree with its own page.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from carbon_r.money import round2


class LedgerRow(BaseModel):
    """One purchase as the ledger prints it. `item_id` ties it to the spend answer key."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str = Field(pattern=r"^spend_\d{3}$")
    # A supplier invoice number: unique on the page, carries no hint of the category, and is
    # what an eval matches a read row to its key row by.
    reference: str = Field(min_length=1)
    date: date
    description: str = Field(min_length=1)
    currency: Literal["SGD", "USD"]
    amount: Decimal = Field(gt=0)


class PurchaseLedger(BaseModel):
    """One ledger page, with the totals it prints re-derived from its own rows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1"] = "1"
    doc_id: str = Field(pattern=r"^ledger_\d{3}$")
    doc_kind: Literal["purchase_ledger"] = "purchase_ledger"
    generator_seed: int
    generator_version: str

    layout_id: str = Field(min_length=1)
    is_holdout_layout: bool = False
    difficulty_tier: Literal["clean", "moderate", "hard"] = "clean"
    degradation: dict = Field(default_factory=dict)
    # Which half of the spend key this ledger's rows come from. A ledger never mixes the
    # dev and test splits, so scoring a split never touches the other's documents.
    split: Literal["dev", "test", "holdout", "final"]

    business_name: str = Field(min_length=1)
    ledger_title: str = Field(min_length=1)
    document_date: date
    period_start: date
    period_end: date

    rows: tuple[LedgerRow, ...] = Field(min_length=1)
    # The total printed per currency at the foot of the page: a decoy, and a check.
    currency_totals: dict[str, Decimal]

    @property
    def currencies(self) -> list[str]:
        return sorted({r.currency for r in self.rows})

    @model_validator(mode="after")
    def _closes(self) -> "PurchaseLedger":
        if self.period_start > self.period_end:
            raise ValueError(f"period_start {self.period_start} is after {self.period_end}")
        if self.document_date < self.period_end:
            raise ValueError("a ledger cannot be printed before its period has ended")
        ids = [r.item_id for r in self.rows]
        refs = [r.reference for r in self.rows]
        if len(set(ids)) != len(ids) or len(set(refs)) != len(refs):
            raise ValueError("ledger rows repeat an item id or a reference")
        outside = [
            r.reference for r in self.rows if not self.period_start <= r.date <= self.period_end
        ]
        if outside:
            raise ValueError(f"rows {outside} fall outside the ledger period")
        if sorted(self.rows, key=lambda r: (r.date, r.reference)) != list(self.rows):
            raise ValueError("rows must be in date order, as a ledger prints them")
        for currency in self.currencies:
            total = round2(sum((r.amount for r in self.rows if r.currency == currency), Decimal(0)))
            if self.currency_totals.get(currency) != total:
                raise ValueError(
                    f"{currency} total {self.currency_totals.get(currency)} != sum of rows {total}"
                )
        if set(self.currency_totals) != set(self.currencies):
            raise ValueError("a total is printed for a currency with no rows, or one is missing")
        return self


__all__ = ["LedgerRow", "PurchaseLedger"]
