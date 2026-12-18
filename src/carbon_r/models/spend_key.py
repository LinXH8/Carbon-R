"""The spend-matching eval's answer key: purchases, and the category each one belongs to.

Rule 4: this key is hand-labelled by the author from the EPA file's own category titles, never
from model output. The purchases are invented inputs; the label on each is a judgement, and a
judgement can be wrong, so the key records which ones the author marked for review.

What a label means
------------------
`naics_code` is the one category the author judges the purchase belongs to, or `None` when it
cannot be categorised from the description alone - then the tool is expected to put the item
back to the user ("please categorise this item"), and doing so is the CORRECT outcome. Naming
a category for such an item is a wrong answer however plausible the category looks.

`alt_codes` are other categories the author accepts. A match on `naics_code` is *exact*, a
match on an alt is *acceptable*; the eval reports both, because the headline number depends on
which one is meant and a reader should be able to see the difference.

Amounts, currencies and dates are generator inputs (`scripts/make_spend_worksheet.py`), not
labels. They are what the Scope 3 total eval multiplies, so they are held as exact decimals.

The split is fixed by a seeded shuffle. Dev chooses the thresholds; test is run once after
they are frozen.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from carbon_r.config import PROJECT_ROOT

SPEND_KEY_PATH = PROJECT_ROOT / "data" / "evals" / "spend_items.json"


class SpendItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^spend_\d{3}$")
    split: Literal["dev", "test", "holdout", "final", "final2"]
    description: str = Field(min_length=1)
    amount: Decimal = Field(gt=0)
    currency: Literal["SGD", "USD"]
    spent_on: date

    # The author's label. None means "cannot be categorised from the description".
    naics_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    alt_codes: tuple[str, ...] = ()
    note: str = ""
    # The author flagged the label as uncertain. Carried so a result can say how many of the
    # items it was scored on were ones the author was unsure of.
    review: bool = False
    # Set for items labelled after the key's own date, so it is on record that a split was
    # labelled after an earlier split's results existed.
    labelled_on: date | None = None
    # Where the author found the label: `index` (looked up in the Census NAICS index) or `own`
    # (their own reading of the category titles). Matters once the matcher searches that same
    # index: items labelled from it are easier for the matcher than their label alone shows, so
    # results are reported for the two groups separately. None for items labelled before the
    # field existed.
    label_source: Literal["index", "own"] | None = None

    @property
    def categorisable(self) -> bool:
        return self.naics_code is not None

    @property
    def category(self) -> str | None:
        """The `emission_factors.category` of the label."""
        return f"naics_{self.naics_code}" if self.naics_code else None

    @property
    def acceptable_categories(self) -> frozenset[str]:
        return frozenset(
            f"naics_{c}" for c in ((self.naics_code,) if self.naics_code else ()) + self.alt_codes
        )

    @model_validator(mode="after")
    def _alts_need_a_label(self) -> SpendItem:
        if self.naics_code is None and self.alt_codes:
            raise ValueError(f"{self.id}: alt_codes on an item labelled as not categorisable")
        if self.naics_code in self.alt_codes:
            raise ValueError(f"{self.id}: the main code is repeated in alt_codes")
        return self


class SpendKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"] = "1"
    labelled_by: str = Field(min_length=1)
    labelled_on: date
    label_source: str = Field(min_length=1)
    items: tuple[SpendItem, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> SpendKey:
        ids = [i.id for i in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("spend item ids repeat")
        return self

    def split(self, name: str) -> list[SpendItem]:
        """One split, or a group: `pool` (dev + test), `seen` (dev + test + holdout: what the
        redesigned matcher was built and tuned on) or `developed` (seen + final: every item whose
        results have been read, so everything a later change may be developed on)."""
        groups = {
            "pool": ("dev", "test"),
            "seen": ("dev", "test", "holdout"),
            "developed": ("dev", "test", "holdout", "final"),
        }
        wanted = groups.get(name, (name,))
        return [i for i in self.items if i.split in wanted]

    def by_id(self) -> dict[str, SpendItem]:
        return {i.id: i for i in self.items}


def load_spend_key(path: Path = SPEND_KEY_PATH) -> SpendKey:
    return SpendKey.model_validate(json.loads(path.read_text(encoding="utf-8")))


__all__ = ["SPEND_KEY_PATH", "SpendItem", "SpendKey", "load_spend_key"]
