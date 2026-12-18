"""Write the worksheet for a second unseen spend set (81 new purchases), to be labelled by hand.

    uv run python scripts/make_final2_worksheet.py

Why. The final set was run once, and its misses have since been read, so it is development data
like the 135 items before it. The planned change to the suggestion step (show five suggestions
instead of three, the default rule unchanged) is developed on those 216 seen items and then run
once on this set, which nothing has been built or tuned on. Nobody opens a model's output for these
items until the design is frozen and the criteria are committed.

Rule 4 (CLAUDE.md) as before: the purchases are invented inputs; which category each belongs to is
the author's judgement; no category suggestion is written anywhere here. Fill `naics_code` (or NONE
when the description cannot be categorised), `alt_codes` and `note`, looking codes up in
`epa_categories.csv`.

`label_source` as for the final set: `index` if the label was found in the Census NAICS index,
`own` if it is the author's own reading of the category titles. Every row needs one, including NONE
rows (`own` if decided from the description alone).

Writes `data/generated/spend_labelling/spend_items_final2_worksheet.csv` (git-ignored) and refuses
to overwrite it. Ids continue from the final set (`spend_217` onward); the split is `final2`.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from decimal import Decimal

from carbon_r.config import PROJECT_ROOT
from make_final_worksheet import DESCRIPTIONS as FINAL_SET
from make_holdout_worksheet import DESCRIPTIONS as HOLDOUT_SET
from make_spend_worksheet import DESCRIPTIONS as FIRST_SET

SEED = 20261219
FIRST_ID = 217  # the earlier worksheets hold spend_001 to spend_216
OUT_DIR = PROJECT_ROOT / "data" / "generated" / "spend_labelling"
USD_EVERY = 11

DESCRIPTIONS: tuple[str, ...] = (
    # ingredients and drinks
    "sambal chilli paste",
    "tofu puffs",
    "long beans",
    "kailan",
    "chicken wings",
    "pork ribs",
    "prawns",
    "mackerel fillets",
    "olive oil",
    "light soy sauce",
    "oyster sauce",
    "dried scallops",
    "peanuts",
    "chilli oil",
    "bread rolls",
    "eggs",
    "sliced cheese",
    "condensed milk",
    "ground coffee beans",
    "black tea leaves",
    "bottled mineral water",
    "orange juice",
    "ice cubes",
    "curry powder",
    "white vinegar",
    "wheat flour",
    # packaging and consumables
    "takeaway paper cups",
    "plastic cutlery",
    "foam food containers",
    "aluminium foil",
    "parchment sheets for the steamers",
    "wooden stirrers",
    "greaseproof paper",
    "table candles",
    "bleach",
    "floor cleaner",
    "air freshener",
    "cardboard boxes",
    "adhesive tape",
    # equipment
    "gas stove",
    "freezer",
    "dishwasher machine",
    "microwave oven",
    "food processor",
    "water filter",
    "wok burner",
    "display fridge",
    "receipt printer",
    "ceiling fans",
    "bar stools",
    "point-of-sale terminal",
    # services
    "fumigation of the storeroom",
    "drain unblocking",
    "laundry services",
    "website hosting",
    "courier delivery fees",
    "legal advice",
    "food hygiene certification course",
    "air-conditioning servicing",
    "signage installation",
    "bookkeeping services",
    # too vague to categorise, by intent (the author decides)
    "miscellaneous",
    "sundry purchases",
    "inventory",
    "goods",
    "materials",
    "purchase order",
    "top-up",
    "payment on account",
    "expenses",
    "charges",
    "fees",
    "general",
    "balance",
    "advance",
    "project cost",
    "special order",
    "assorted",
    "handling",
    "contra",
    "contract work",
    "ad hoc",
    "other costs",
)


def build() -> list[dict]:
    earlier = {d.casefold() for d in (*FIRST_SET, *HOLDOUT_SET, *FINAL_SET)}
    clash = {d for d in DESCRIPTIONS if d.casefold() in earlier}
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
                "split": "final2",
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
    target = OUT_DIR / "spend_items_final2_worksheet.csv"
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
