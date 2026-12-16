"""Load the US EPA supply-chain emission factors (spend-based Scope 3). Idempotent, checkable.

    uv run python scripts/load_epa_factors.py            (or: make seed-epa)
    uv run python scripts/load_epa_factors.py --verify    diff the literals against the CSV
    uv run python scripts/load_epa_factors.py --export    rewrite the literals from the CSV

Why a committed literals file rather than reading the CSV at load time
---------------------------------------------------------------------
Same reason as `load_desnz_factors.py`: the CSV is in git-ignored `data/raw/`, and a fresh
clone must still be able to seed. `data/epa_supply_chain_factors_v1_3_0.json` carries the
loaded values; `--verify` re-reads the publisher's own CSV and diffs against them, so the
transcription is checkable whenever the file is present. `--export` is the only thing that
writes the literals, and it writes them from the CSV, never by hand.

Which column, and why
---------------------
`Supply Chain Emission Factors with Margins` (SEF+MEF), because it is stated in purchaser
prices, the price basis of an invoice. The documentation says not to add SEF or MEF to it,
which would double count. SEF and MEF are kept in the literals and in `notes` so the
figure can be re-derived, but only the combined factor is loaded as `factor`.

**The factor is in 2022 US dollars and is not adjusted to the spend year.** The
documentation calls that adjustment "OPTIONAL but RECOMMENDED" and needs a
commodity-specific price index that has not been sourced. See docs/SOURCES.md section 18.
Every result that uses these rows states it.

Identity of a row
-----------------
`category` is `naics_<2017 NAICS code>`; `unit` is the publisher's own string, verbatim
(`kg CO2e/2022 USD, purchaser price`); `year` is 2022, the year of the GHG data and of the
dollar. The unit string is matched exactly by `calculate_emissions`, so it reproduces the
publisher rather than tidying it.
"""

import argparse
import csv
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg

from carbon_r.config import PROJECT_ROOT
from carbon_r.db import DatabaseNotConfiguredError, connect

MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"
CSV_PATH = (
    PROJECT_ROOT / "data" / "raw" / "SupplyChainGHGEmissionFactors_v1.3.0_NAICS_CO2e_USD2022.csv"
)
LITERALS_PATH = PROJECT_ROOT / "data" / "epa_supply_chain_factors_v1_3_0.json"

EXPECTED_ROWS = 1016  # the documentation: factors for 1,016 US commodities

PUBLISHER = "U.S. Environmental Protection Agency, Office of Research and Development"
LICENCE = "EPA Data License (public domain, 17 U.S.C. 105)"
SOURCE_DOCUMENT = (
    "Supply Chain Greenhouse Gas Emission Factors v1.3 by NAICS-6, v1.3.0, "
    "SupplyChainGHGEmissionFactors_v1.3.0_NAICS_CO2e_USD2022.csv"
)
SOURCE_URL = "https://doi.org/10.23719/1531143"
RETRIEVED_AT = date(2026, 12, 14)

CATEGORY_PREFIX = "naics_"
FACTOR_COLUMN = "Supply Chain Emission Factors with Margins"
YEAR = 2022
SCOPE = 3
METHOD = "spend-based"
GAS_BASIS = "CO2e"
JURISDICTION = "US"

# The CSV's own headers, so a layout change in a later release fails loudly.
COLUMNS = {
    "naics": "2017 NAICS Code",
    "title": "2017 NAICS Title",
    "ghg": "GHG",
    "unit": "Unit",
    "sef": "Supply Chain Emission Factors without Margins",
    "mef": "Margins of Supply Chain Emission Factors",
    "sef_mef": FACTOR_COLUMN,
    "useeio": "Reference USEEIO Code",
}

UPSERT = """
insert into emission_factors (
    category, factor, unit, year, publisher, source_document, source_url,
    source_page, retrieved_at, jurisdiction, verified, notes, scope, method, gas_basis
) values (
    %(category)s, %(factor)s, %(unit)s, %(year)s, %(publisher)s, %(source_document)s,
    %(source_url)s, %(source_page)s, %(retrieved_at)s, %(jurisdiction)s, %(verified)s,
    %(notes)s, %(scope)s, %(method)s, %(gas_basis)s
)
on conflict (category, unit, year) do update set
    factor          = excluded.factor,
    publisher       = excluded.publisher,
    source_document = excluded.source_document,
    source_url      = excluded.source_url,
    source_page     = excluded.source_page,
    retrieved_at    = excluded.retrieved_at,
    jurisdiction    = excluded.jurisdiction,
    verified        = excluded.verified,
    notes           = excluded.notes,
    scope           = excluded.scope,
    method          = excluded.method,
    gas_basis       = excluded.gas_basis
returning (xmax = 0) as inserted
"""


# --- the literals -----------------------------------------------------------------------


def read_csv(path: Path = CSV_PATH) -> list[dict]:
    """The publisher's CSV as literal records. Values stay strings: nothing is rounded."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in COLUMNS.values() if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"CSV is missing expected columns: {missing}")
        records = []
        for line in reader:
            records.append(
                {
                    "naics": line[COLUMNS["naics"]],
                    "title": line[COLUMNS["title"]],
                    "ghg": line[COLUMNS["ghg"]],
                    "unit": line[COLUMNS["unit"]],
                    "sef": line[COLUMNS["sef"]],
                    "mef": line[COLUMNS["mef"]],
                    "sef_mef": line[COLUMNS["sef_mef"]],
                    "useeio": line[COLUMNS["useeio"]],
                }
            )
    return records


def read_literals(path: Path = LITERALS_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["factors"]


def export() -> int:
    if not CSV_PATH.exists():
        print(f"MISSING {CSV_PATH.relative_to(PROJECT_ROOT)}", file=sys.stderr)
        return 1
    records = read_csv()
    document = {
        "source_document": SOURCE_DOCUMENT,
        "source_url": SOURCE_URL,
        "retrieved_at": RETRIEVED_AT.isoformat(),
        "note": (
            "Generated by `scripts/load_epa_factors.py --export` from the publisher's CSV; "
            "never edited by hand. `--verify` diffs it against the CSV."
        ),
        "factors": records,
    }
    LITERALS_PATH.write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(records)} rows to {LITERALS_PATH.relative_to(PROJECT_ROOT)}")
    return 0


def rows(literals: list[dict] | None = None) -> list[dict]:
    """Every factor row to load, in a stable order. Pure - no CSV, no database."""
    out: list[dict] = []
    for record in literals if literals is not None else read_literals():
        out.append(
            {
                "category": f"{CATEGORY_PREFIX}{record['naics']}",
                "factor": Decimal(record["sef_mef"]),
                "unit": record["unit"],
                "year": YEAR,
                "publisher": PUBLISHER,
                "source_document": SOURCE_DOCUMENT,
                "source_url": SOURCE_URL,
                # A CSV has no page: the row is found by its NAICS code.
                "source_page": (f"NAICS 2017 code {record['naics']}, column '{FACTOR_COLUMN}'"),
                "retrieved_at": RETRIEVED_AT,
                "jurisdiction": JURISDICTION,
                "verified": True,
                "notes": (
                    f"{record['title']}. Spend-based factor in 2022 USD at purchaser prices, "
                    f"not adjusted to the spend year. Without margins {record['sef']}, "
                    f"margins {record['mef']}, with margins {record['sef_mef']}; "
                    f"USEEIO code {record['useeio']}. Licence: {LICENCE}."
                ),
                "scope": SCOPE,
                "method": METHOD,
                "gas_basis": GAS_BASIS,
            }
        )
    return out


# --- verification against the publisher's own file --------------------------------------


def verify() -> int:
    """Diff every literal against the CSV. Returns a process exit code."""
    if not CSV_PATH.exists():
        print(f"MISSING {CSV_PATH.relative_to(PROJECT_ROOT)}")
        return 1
    if not LITERALS_PATH.exists():
        print(f"MISSING {LITERALS_PATH.relative_to(PROJECT_ROOT)} - run --export")
        return 1

    csv_records = read_csv()
    literals = read_literals()
    problems = 0

    if len(csv_records) != EXPECTED_ROWS:
        print(f"CSV has {len(csv_records)} rows; the documentation says {EXPECTED_ROWS}")
        problems += 1
    if len(literals) != len(csv_records):
        print(f"literals have {len(literals)} rows, CSV has {len(csv_records)}")
        problems += 1

    by_code = {r["naics"]: r for r in csv_records}
    if len(by_code) != len(csv_records):
        print("CSV repeats a NAICS code")
        problems += 1

    for literal in literals:
        source = by_code.get(literal["naics"])
        if source is None:
            print(f"  {literal['naics']} not in the CSV")
            problems += 1
        elif literal != source:
            print(f"  {literal['naics']} differs: literal {literal}, CSV {source}")
            problems += 1

    for record in csv_records:
        if Decimal(record["sef"]) + Decimal(record["mef"]) != Decimal(record["sef_mef"]):
            # A check on the publisher's file, not on ours: reported, not a failure of
            # the transcription, because the publisher rounds each column on its own.
            gap = abs(Decimal(record["sef"]) + Decimal(record["mef"]) - Decimal(record["sef_mef"]))
            if gap > Decimal("0.002"):
                print(f"  {record['naics']} SEF + MEF != SEF+MEF by {gap}")
                problems += 1
        if record["ghg"] != "All GHGs" or "2022 USD" not in record["unit"]:
            print(f"  {record['naics']} unexpected GHG/unit: {record['ghg']!r} {record['unit']!r}")
            problems += 1

    units = {r["unit"] for r in csv_records}
    if len(units) != 1:
        print(f"CSV has more than one unit string: {sorted(units)}")
        problems += 1

    print(f"{len(literals)} literals checked against the publisher's CSV, {problems} problem(s)")
    return 0 if problems == 0 else 1


# --- loading ----------------------------------------------------------------------------


def apply_migrations(conn: psycopg.Connection) -> list[Path]:
    applied = sorted(MIGRATIONS_DIR.glob("*.sql"))
    for path in applied:
        conn.execute(path.read_text())
    return applied


def load() -> int:
    to_load = rows()
    try:
        with connect() as conn:
            for path in apply_migrations(conn):
                print(f"migration  {path.name}")

            inserted = unchanged = 0
            for row in to_load:
                result = conn.execute(UPSERT, row).fetchone()
                if result is not None and result[0]:
                    inserted += 1
                else:
                    unchanged += 1

            total, verified = conn.execute(
                """
                select count(*), bool_and(verified)
                  from emission_factors
                 where publisher = %s and year = %s
                """,
                (PUBLISHER, YEAR),
            ).fetchone()
    except DatabaseNotConfiguredError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2
    except psycopg.Error as exc:
        print(f"Database error: {exc}", file=sys.stderr)
        return 1

    print(f"\nEPA: {inserted} inserted, {unchanged} unchanged/updated")
    print(f"  {total} rows in emission_factors for {YEAR}, verified={verified}")
    print(f"  publisher {PUBLISHER}")
    print(f"  jurisdiction {JURISDICTION}, scope {SCOPE}, method {METHOD}, basis {GAS_BASIS}")
    print(f"  licence {LICENCE}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--verify",
        action="store_true",
        help="re-read the CSV and diff against the literals; touches no database",
    )
    group.add_argument(
        "--export",
        action="store_true",
        help="rewrite the literals file from the CSV; touches no database",
    )
    args = parser.parse_args()
    if args.verify:
        return verify()
    if args.export:
        return export()
    return load()


if __name__ == "__main__":
    raise SystemExit(main())
