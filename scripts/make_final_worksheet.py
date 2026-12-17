"""Write the worksheet for the final held-out spend set (81 new purchases), to be labelled by hand.

    uv run python scripts/make_final_worksheet.py

Why. The 81-item held-out set was run once and its result was bad (see docs/blocks/TIER3_BLOCK2.md),
so it has been seen and is now development data, like the 54 before it: 135 items to build and
tune a redesigned matcher on. This is a fresh set that nothing has been built or tuned on. It is run
once, at the end, after the design is frozen and the criteria in the block record are committed.

Rule 4 (CLAUDE.md) as before: the purchases are invented inputs; which category each belongs to is
the author's judgement; no category suggestion is written anywhere here. Fill `naics_code` (or NONE
when the description cannot be categorised), `alt_codes` and `note`, looking codes up in
`epa_categories.csv`.

One new column, `label_source`: write `index` if you found the label in the Census NAICS index, or
`own` if it is your own reading of the category titles. The redesigned matcher searches that same
index, so items labelled from it are easier than they look; results are reported for both groups.
Every row needs one, including NONE rows (`own` if you decided from the description alone).

Writes `data/generated/spend_labelling/spend_items_final_worksheet.csv` (git-ignored) and refuses to
overwrite it. Ids continue from the held-out set (`spend_136` onward); the split is `final`.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from decimal import Decimal

from carbon_r.config import PROJECT_ROOT
from make_holdout_worksheet import DESCRIPTIONS as HOLDOUT_SET
from make_spend_worksheet import DESCRIPTIONS as FIRST_SET

SEED = 20261218
FIRST_ID = 136  # the earlier worksheets hold spend_001 to spend_135
OUT_DIR = PROJECT_ROOT / "data" / "generated" / "spend_labelling"
USD_EVERY = 11

DESCRIPTIONS: tuple[str, ...] = (
    # ingredients and drinks
    "chicken rice paste",
    "pandan leaves",
    "kecap manis",
    "belacan",
    "fish balls",
    "laksa paste",
    "coconut milk",
    "palm sugar",
    "dried anchovies",
    "century eggs",
    "bean curd skin",
    "rice noodles",
    "glutinous rice",
    "tapioca starch",
    "pork lard",
    "duck",
    "squid",
    "crabs",
    "tamarind paste",
    "lemongrass and galangal",
    "canned sardines",
    "soda syrup for the fountain machine",
    "beer in bottles",
    "sparkling water",
    # packaging and consumables
    "kraft paper bags",
    "aluminium takeaway trays",
    "sauce cups with lids",
    "labels and stickers",
    "bubble wrap",
    "paper chopstick sleeves",
    "trash bags",
    "cleaning spray bottles",
    "dish sponges and scourers",
    "napkin dispensers",
    "charcoal for the grill",
    "disposable gloves",
    "stationery for the office",
    # equipment
    "rice cooker",
    "deep fryer",
    "commercial blender",
    "kitchen exhaust fan",
    "chiller cabinet",
    "weighing scale",
    "kitchen trolley",
    "storage shelves",
    "knife sharpener",
    "coffee machine",
    "air curtain for the entrance",
    "cash drawer",
    "tablet for taking orders",
    "CCTV cameras",
    # services
    "linen rental",
    "waste cooking oil collection",
    "deep cleaning of the kitchen",
    "business licence renewal",
    "accounting software",
    "photocopying and printing",
    "warehouse storage rental",
    "forklift hire",
    "shop fit-out works",
    "plumbing repair",
    "electrical repair",
    "painting of the dining area",
    "locksmith",
    "music licence for the restaurant",
    "flyer distribution",
    "insurance for the delivery van",
    "vehicle servicing",
    "parking charges",
    "translation services",
    "interior design consultation",
    # too vague to categorise, by intent (the author decides)
    "sundries",
    "adjustments",
    "bulk order",
    "others",
    "supplies",
    "reimbursement",
    "service charge",
    "deposit",
    "monthly fee",
    "items",
)


def build() -> list[dict]:
    earlier = set(FIRST_SET) | set(HOLDOUT_SET)
    clash = set(DESCRIPTIONS) & earlier
    if clash:
        raise ValueError(f"descriptions already in an earlier set: {sorted(clash)}")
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
                "split": "final",
                "description": description,
                "amount": f"{amount:.2f}",
                "currency": "USD" if (i + 1) % USD_EVERY == 0 else "SGD",
                "spent_on": spent_on.isoformat(),
                "naics_code": "",
                "alt_codes": "",
                "label_source": "",
                "note": "",
            }
        )
    return rows


def main() -> int:
    target = OUT_DIR / "spend_items_final_worksheet.csv"
    if target.exists():
        print(f"REFUSED: {target} exists and may hold labels.")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = build()
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(
        f"wrote {len(rows)} items to {target.relative_to(PROJECT_ROOT)}"
        "  <- fill naics_code and label_source"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
