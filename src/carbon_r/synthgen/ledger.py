"""Build synthetic purchase ledgers from the hand-labelled spend key.

Plain Python, no model provider, no database (CLAUDE.md rule 1). The direction of information
is the same as every other generator:

    synthgen : answer   -> document
    extraction: document -> answer
    eval      : do the two answers match?

The rows' descriptions, amounts, currencies and dates are the spend key's. This module only
decides how they are grouped onto pages and what the page prints around them (a title, a
reference per row, a total per currency), so a ledger adds no label: the category of each row
is the key's, joined on `item_id`.

Grouping is by split, then by id, in fixed chunks, so no ledger mixes dev and test items and a
change to one ledger never shifts another. Layouts alternate within a split, so each split
sees both.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from carbon_r.models.purchase_ledger import LedgerRow, PurchaseLedger
from carbon_r.models.spend_key import SpendKey
from carbon_r.money import round2
from carbon_r.synthgen.rng import doc_rng

DOC_KIND = "purchase_ledger"
DOC_ID_PREFIX = "ledger"
DEFAULT_SEED = 20261217
GENERATOR_VERSION = "synthgen-ledger-1"
ROWS_PER_LEDGER = 9
LAYOUT_IDS = ("ledger_a", "ledger_b")
# Days between the last purchase on the page and the day it was printed.
PRINT_LAG_DAYS = (1, 6)
BUSINESS_NAME = "Makan Mates Pte Ltd"


def _reference(rng, taken: set[str]) -> str:
    while True:
        ref = f"INV-{rng.randint(10000, 99999)}"
        if ref not in taken:
            taken.add(ref)
            return ref


def build_ledgers(key: SpendKey, seed: int = DEFAULT_SEED) -> list[PurchaseLedger]:
    """Every ledger, dev first then test, numbered in that order. Deterministic for a seed."""
    ledgers: list[PurchaseLedger] = []
    number = 0
    for split in ("dev", "test", "holdout", "final"):
        items = sorted(key.split(split), key=lambda i: i.id)
        for start in range(0, len(items), ROWS_PER_LEDGER):
            chunk = items[start : start + ROWS_PER_LEDGER]
            number += 1
            doc_id = f"{DOC_ID_PREFIX}_{number:03d}"
            rng = doc_rng(seed, doc_id, DOC_KIND)
            taken: set[str] = set()
            rows = sorted(
                (
                    LedgerRow(
                        item_id=item.id,
                        reference=_reference(rng, taken),
                        date=item.spent_on,
                        description=item.description,
                        currency=item.currency,
                        amount=item.amount,
                    )
                    for item in chunk
                ),
                key=lambda r: (r.date, r.reference),
            )
            period_start, period_end = rows[0].date, rows[-1].date
            totals = {
                currency: round2(
                    sum((r.amount for r in rows if r.currency == currency), Decimal(0))
                )
                for currency in sorted({r.currency for r in rows})
            }
            layout_id = LAYOUT_IDS[(number - 1) % len(LAYOUT_IDS)]
            ledgers.append(
                PurchaseLedger(
                    doc_id=doc_id,
                    generator_seed=seed,
                    generator_version=GENERATOR_VERSION,
                    layout_id=layout_id,
                    split=split,
                    business_name=BUSINESS_NAME,
                    ledger_title=f"Purchases ledger, batch {number}",
                    document_date=period_end + timedelta(days=rng.randint(*PRINT_LAG_DAYS)),
                    period_start=period_start,
                    period_end=period_end,
                    rows=tuple(rows),
                    currency_totals=totals,
                )
            )
    return ledgers


__all__ = ["BUSINESS_NAME", "DEFAULT_SEED", "GENERATOR_VERSION", "build_ledgers"]
