"""Turn the author's labelled worksheet into the committed spend-matching answer key.

    uv run python scripts/export_spend_key.py            (or: make spend-key)

Reads `data/generated/spend_labelling/spend_items_worksheet.csv` (git-ignored; the author
fills `naics_code`, `alt_codes` and `note` by hand - see `make_spend_worksheet.py`) and writes
`data/evals/spend_items.json`. It checks every code against the EPA literals, so a typo cannot
become a label for a category that does not exist, and refuses a worksheet with a blank label.

Nothing is labelled here. A row whose note starts with `REVIEW:` (colon included, so
"Reviewed by ..." is not one) is carried into the key with `review: true`, so a result can say
how many scored items the author was unsure of.
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import date

from carbon_r.config import PROJECT_ROOT
from carbon_r.models.spend_key import SPEND_KEY_PATH, SpendItem, SpendKey
from load_epa_factors import read_literals

LABELLING_DIR = PROJECT_ROOT / "data" / "generated" / "spend_labelling"
WORKSHEET = LABELLING_DIR / "spend_items_worksheet.csv"
# The held-out set, labelled after the first test result existed. Optional: absent until made.
HOLDOUT_WORKSHEET = LABELLING_DIR / "spend_items_holdout_worksheet_filled.csv"
# The final set, for the redesigned matcher. Optional until the author has labelled it. Its rows
# also carry `label_source` (index or own), required here.
FINAL_WORKSHEET = LABELLING_DIR / "spend_items_final_worksheet_filled.csv"
# The second unseen set, for the five-suggestion design; same columns as the final set.
FINAL2_WORKSHEET = LABELLING_DIR / "spend_items_final2_worksheet_filled.csv"
LABELLED_BY = "Lin Xiang Hong"
LABELLED_ON = date(2026, 12, 16)
LABEL_SOURCE = (
    "Hand-labelled by the author from the titles in the EPA Supply Chain GHG Emission Factors "
    "v1.3.0 file (and the US Census NAICS index where a note says so). Not labelled from model "
    "output (CLAUDE.md rule 4)."
)


def read_worksheet(path=WORKSHEET) -> list[dict]:
    """The rows, each tagged with the day the file was last saved: when it was labelled."""
    saved = date.fromtimestamp(path.stat().st_mtime)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [row | {"_labelled_on": saved} for row in csv.DictReader(handle)]


def build(rows: list[dict], known_codes: set[str], labelled_on: date | None = None) -> SpendKey:
    """Pure: worksheet rows to a validated key. Raises ValueError on any bad label."""
    items = []
    for row in rows:
        code = row["naics_code"].strip()
        if not code:
            raise ValueError(f"{row['id']}: naics_code is blank - label every row (NONE if vague)")
        alts = tuple(a.strip() for a in row["alt_codes"].split(";") if a.strip())
        main = None if code.upper() == "NONE" else code
        for c in ((main,) if main else ()) + alts:
            if c not in known_codes:
                raise ValueError(f"{row['id']}: {c} is not an EPA category in the literals")
        note = row["note"].strip()
        source = (row.get("label_source") or "").strip().lower()
        if row["split"] in ("final", "final2") and source not in ("index", "own"):
            raise ValueError(f"{row['id']}: label_source must be 'index' or 'own', got {source!r}")
        items.append(
            SpendItem(
                id=row["id"],
                split=row["split"],
                description=row["description"].strip(),
                amount=row["amount"],
                currency=row["currency"],
                spent_on=row["spent_on"],
                naics_code=main,
                alt_codes=alts,
                note=note,
                review=note.startswith("REVIEW:"),
                labelled_on=(
                    row.get("_labelled_on") or labelled_on
                    if row["split"] in ("holdout", "final", "final2")
                    else None
                ),
                label_source=source or None,
            )
        )
    return SpendKey(
        labelled_by=LABELLED_BY,
        labelled_on=LABELLED_ON,
        label_source=LABEL_SOURCE,
        items=tuple(items),
    )


def main() -> int:
    if not WORKSHEET.exists():
        print(f"MISSING {WORKSHEET.relative_to(PROJECT_ROOT)}", file=sys.stderr)
        return 1
    known = {r["naics"] for r in read_literals()}
    try:
        rows = read_worksheet()
        if HOLDOUT_WORKSHEET.exists():
            rows += read_worksheet(HOLDOUT_WORKSHEET)
        if FINAL_WORKSHEET.exists():
            rows += read_worksheet(FINAL_WORKSHEET)
        if FINAL2_WORKSHEET.exists():
            rows += read_worksheet(FINAL2_WORKSHEET)
        key = build(rows, known, labelled_on=date.today())
    except ValueError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    SPEND_KEY_PATH.write_text(
        json.dumps(key.model_dump(mode="json"), indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    dev, test, holdout, final, final2 = (
        len(key.split(s)) for s in ("dev", "test", "holdout", "final", "final2")
    )
    none = sum(not i.categorisable for i in key.items)
    review = sum(i.review for i in key.items)
    print(
        f"wrote {len(key.items)} items ({dev} dev, {test} test, {holdout} holdout, "
        f"{final} final, {final2} final2) to "
        f"{SPEND_KEY_PATH.relative_to(PROJECT_ROOT)}; {none} not categorisable, "
        f"{review} marked REVIEW"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
