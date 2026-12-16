"""Write the worksheet the author labels by hand for the spend-matching eval.

    uv run python scripts/make_spend_worksheet.py

Rule 4 (CLAUDE.md): an answer key is produced by the generator or hand-labelled from a primary
document, never labelled from model output. The purchases below are invented inputs (a
restaurant kitchen's ledger, the Makan Mates worked example); which EPA category each one
belongs to is a judgement, so the worksheet leaves it blank and the author fills it in from the
EPA file's own titles. No category suggestion is written anywhere here.

Writes to `data/generated/spend_labelling/` (git-ignored, like the peer verification
worksheets):

    spend_items_worksheet.csv   id, split, description, amount, currency, spent_on, then the
                                columns to fill: naics_code, alt_codes, note
    epa_categories.csv          the 1,016 NAICS codes and titles, to look up from

How to fill `naics_code`: the 6-digit 2017 NAICS code of the category the item belongs to, or
NONE when no category can be named from the description alone (the tool is then expected to
put the item back to the user). `alt_codes` lists other codes that are also acceptable,
separated by `;`. `note` is free text.

The dev/test split is a seeded shuffle, fixed here, so it cannot be steered by how a model does
on an item. Dev is for choosing the thresholds; test is run once, after they are frozen.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from decimal import Decimal

from carbon_r.config import PROJECT_ROOT
from load_epa_factors import read_csv

SEED = 20261216
OUT_DIR = PROJECT_ROOT / "data" / "generated" / "spend_labelling"

# Invented purchases for a restaurant kitchen. Descriptions only, no categories. A mix of
# plain ingredients, packaging and consumables, services, equipment, and descriptions too vague
# to categorise; which is which is for the author to say when labelling, not for this file.
DESCRIPTIONS: tuple[str, ...] = (
    "wheat flour for noodles",
    "fresh eggs",
    "frozen chicken wings",
    "pork belly",
    "frozen prawns",
    "fresh fish fillets",
    "cooking oil",
    "jasmine rice",
    "soy sauce",
    "bok choy and other leafy vegetables",
    "bean sprouts",
    "tofu",
    "fresh milk",
    "white sugar",
    "roasted coffee beans",
    "tea leaves",
    "bottled drinking water",
    "canned soft drinks",
    "beer kegs",
    "fresh noodles from a supplier",
    "hamburger buns",
    "paper takeaway boxes",
    "plastic food containers",
    "paper napkins",
    "disposable wooden chopsticks",
    "aluminium foil rolls",
    "cling film",
    "paper cups",
    "plastic carrier bags",
    "kitchen cleaning chemicals",
    "dishwashing liquid",
    "accounting services",
    "uniform laundry service",
    "pest control",
    "rubbish collection",
    "printing of menus",
    "website design",
    "social media advertising",
    "legal fees",
    "business insurance premium",
    "repair of the walk-in cold room",
    "kitchen exhaust cleaning",
    "courier deliveries",
    "broadband internet subscription",
    "POS terminal rental",
    "staff uniforms",
    "commercial refrigerator",
    "gas range",
    "miscellaneous supplies",
    "sundry expenses",
    "management fee",
    "various items",
    "stuff for the kitchen",
    "petty cash reimbursement",
)

# A few purchases are in US dollars (imported goods); the rest are Singapore dollars.
USD_EVERY = 11


def build() -> list[dict]:
    rng = random.Random(SEED)
    order = list(range(len(DESCRIPTIONS)))
    rng.shuffle(order)
    half = len(order) // 2
    split_of = {i: ("dev" if rank < half else "test") for rank, i in enumerate(order)}

    rows = []
    for i, description in enumerate(DESCRIPTIONS):
        spent_on = date(2025, 1, 1) + timedelta(days=rng.randrange(0, 365))
        amount = Decimal(rng.randrange(4_000, 600_000)) / Decimal(100)
        rows.append(
            {
                "id": f"spend_{i + 1:03d}",
                "split": split_of[i],
                "description": description,
                "amount": f"{amount:.2f}",
                "currency": "USD" if (i + 1) % USD_EVERY == 0 else "SGD",
                "spent_on": spent_on.isoformat(),
                "naics_code": "",
                "alt_codes": "",
                "note": "",
            }
        )
    return rows


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target = OUT_DIR / "spend_items_worksheet.csv"
    if target.exists():
        # The author's hand labels live in this file. Regenerating it would erase them.
        print(f"REFUSED: {target} exists and may hold labels.")
        return 1
    rows = build()
    with (OUT_DIR / "spend_items_worksheet.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    categories = sorted(read_csv(), key=lambda r: r["naics"])
    with (OUT_DIR / "epa_categories.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["naics_code", "title"])
        writer.writerows((r["naics"], r["title"]) for r in categories)

    dev = sum(r["split"] == "dev" for r in rows)
    test = len(rows) - dev
    print(f"wrote {len(rows)} items ({dev} dev, {test} test), {len(categories)} categories")
    print(f"  {OUT_DIR.relative_to(PROJECT_ROOT)}/spend_items_worksheet.csv  <- fill naics_code")
    print(f"  {OUT_DIR.relative_to(PROJECT_ROOT)}/epa_categories.csv         <- look codes up here")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
