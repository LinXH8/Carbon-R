"""Write the worksheet for the held-out spend set, to be labelled by hand.

    uv run python scripts/make_holdout_worksheet.py

Why this exists. The first test split was run once and its results were seen (10 of 23 exact
against dev's 15; see docs/blocks/TIER3_BLOCK2.md). It can no longer be held out: choosing
anything from it would be tuning on the test set. So the original 54 items (dev + test) become
the tuning pool, and this is a fresh set of 81 purchases that nothing has been tuned on. It is
run once, after the thresholds are re-chosen on the pool and frozen.

Rule 4 (CLAUDE.md) holds as before: the purchases below are invented inputs, which category each
belongs to is the author's judgement, and no category suggestion is written anywhere here. The
author fills `naics_code` (or NONE when the description cannot be categorised), `alt_codes` and
`note`, exactly as for the first worksheet, looking codes up in the existing `epa_categories.csv`.

Writes `data/generated/spend_labelling/spend_items_holdout_worksheet.csv` (git-ignored) and
refuses to overwrite it, because the author's labels will be in it. Ids continue from the first
set (`spend_055` onward); every row's split is `holdout`.

The descriptions were written before any model saw them, and were not chosen or filtered by how a
model handles them. About one in eight is vague on purpose; which of them the author counts as
vague is the author's call when labelling, as before.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from decimal import Decimal

from carbon_r.config import PROJECT_ROOT
from make_spend_worksheet import DESCRIPTIONS as FIRST_SET

SEED = 20261217
FIRST_ID = 55  # the first worksheet holds spend_001 to spend_054
OUT_DIR = PROJECT_ROOT / "data" / "generated" / "spend_labelling"
USD_EVERY = 11

DESCRIPTIONS: tuple[str, ...] = (
    # ingredients
    "dried shiitake mushrooms",
    "fresh chilli",
    "garlic and ginger",
    "frozen french fries",
    "chicken breast",
    "beef brisket",
    "lamb shoulder",
    "salmon fillets",
    "canned tomatoes",
    "tomato ketchup",
    "peanut butter",
    "butter",
    "cheddar cheese",
    "yoghurt",
    "ice cream tubs",
    "dried egg noodles",
    "rice vinegar",
    "sesame oil",
    "curry powder and spices",
    "salt and pepper",
    "baking powder and yeast",
    "fresh fruit for desserts",
    "potatoes and onions",
    "frozen dumplings",
    # drinks
    "orange juice cartons",
    "red wine for the restaurant",
    "bottled iced tea",
    "oat milk",
    # packaging and consumables
    "paper straws",
    "plastic cutlery sets",
    "takeaway paper bags",
    "baking paper",
    "glass bottles for sauces",
    "cardboard delivery cartons",
    "kitchen gloves",
    "hand soap",
    "toilet paper",
    "disposable aprons",
    "receipt paper rolls",
    "paper placemats",
    # services
    "cleaning service for the dining area",
    "payroll processing",
    "security guard service",
    "air conditioning servicing",
    "grease trap cleaning",
    "fire extinguisher inspection",
    "photography for the menu",
    "staff training course",
    "recruitment agency fee",
    "bank service charges",
    "mobile phone plan",
    "software subscription for ordering",
    "food delivery platform commission",
    "taxi fares for supplier visits",
    "air freight of imported spices",
    "trucking of frozen goods",
    "equipment hire for the catering event",
    "venue rental for the pop-up",
    # equipment and furnishings
    "wok burners",
    "stainless steel prep tables",
    "dining chairs",
    "dining tables",
    "dishwasher",
    "ice machine",
    "kitchen knives",
    "non-stick pans",
    "ceramic plates and bowls",
    "drinking glasses",
    # other goods
    "work shirts embroidered with the logo",
    "aprons",
    "menu boards",
    "signage for the shopfront",
    "flowers for the tables",
    "cleaning cloths and mops",
    # too vague to categorise, by intent (the author decides)
    "general expenses",
    "other charges",
    "adjustment",
    "purchases",
    "misc",
    "supplier payment",
    "stock",
)


def build() -> list[dict]:
    clash = set(DESCRIPTIONS) & set(FIRST_SET)
    if clash:
        raise ValueError(f"descriptions already in the first set: {sorted(clash)}")
    if len(set(DESCRIPTIONS)) != len(DESCRIPTIONS):
        raise ValueError("a description is repeated")
    rng = random.Random(SEED)
    rows = []
    for i, description in enumerate(DESCRIPTIONS):
        spent_on = date(2025, 1, 1) + timedelta(days=rng.randrange(0, 365))
        amount = Decimal(rng.randrange(4_000, 600_000)) / Decimal(100)
        rows.append(
            {
                "id": f"spend_{FIRST_ID + i:03d}",
                "split": "holdout",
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
    target = OUT_DIR / "spend_items_holdout_worksheet.csv"
    if target.exists():
        print(f"REFUSED: {target} exists and may hold labels.")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = build()
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} items to {target.relative_to(PROJECT_ROOT)}  <- fill naics_code")
    print("  look codes up in epa_categories.csv (already there); NONE if vague")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
