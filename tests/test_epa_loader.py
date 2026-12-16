"""The EPA supply-chain factor loader: which rows, with what provenance, and idempotently.

Same two groups as the DESNZ loader's tests: the rows it will write (pure, always run) and
the diff against the publisher's own CSV (needs the git-ignored file, skips without it).
"""

from decimal import Decimal

import pytest

from load_epa_factors import (
    CSV_PATH,
    EXPECTED_ROWS,
    FACTOR_COLUMN,
    GAS_BASIS,
    JURISDICTION,
    METHOD,
    PUBLISHER,
    SCOPE,
    YEAR,
    read_csv,
    read_literals,
    rows,
)

ROWS = rows()

needs_csv = pytest.mark.skipif(not CSV_PATH.exists(), reason="EPA CSV not downloaded (git-ignored)")


def test_one_row_per_naics_code():
    assert len(ROWS) == EXPECTED_ROWS
    assert len({(r["category"], r["unit"], r["year"]) for r in ROWS}) == EXPECTED_ROWS


def test_every_row_carries_its_provenance():
    for row in ROWS:
        assert row["publisher"] == PUBLISHER
        assert row["source_document"] and row["source_url"].startswith("https://doi.org/")
        assert row["source_page"].startswith("NAICS 2017 code ")
        assert row["retrieved_at"]


def test_rows_are_us_scope_3_spend_based_co2e():
    for row in ROWS:
        assert (row["jurisdiction"], row["scope"], row["method"], row["gas_basis"]) == (
            JURISDICTION,
            SCOPE,
            METHOD,
            GAS_BASIS,
        )
        assert row["year"] == YEAR
        assert row["verified"] is True


def test_the_loaded_factor_is_the_with_margins_column():
    sample = next(r for r in ROWS if r["category"] == "naics_327310")  # cement
    assert sample["factor"] == Decimal("3.924")  # the documentation's Table 2
    assert FACTOR_COLUMN in sample["source_page"]


def test_the_unit_is_the_publishers_own_string_and_states_the_dollar_year():
    assert {r["unit"] for r in ROWS} == {"kg CO2e/2022 USD, purchaser price"}


def test_notes_say_the_factor_is_not_adjusted_to_the_spend_year():
    assert all("not adjusted to the spend year" in r["notes"] for r in ROWS)


def test_no_factor_is_negative():
    assert all(r["factor"] >= 0 for r in ROWS)


@needs_csv
def test_literals_reproduce_the_publishers_csv():
    assert read_literals() == read_csv()
