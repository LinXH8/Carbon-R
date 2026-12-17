"""The Census index loader's pure parts: reading the sheet, filtering to EPA codes, planning."""

import pytest

from embed_index_terms import Item, coverage, items, plan, terms_from_sheet

UNIT = "kg CO2e/2022 USD, purchaser price"
KNOWN = {"311421": (UNIT, 2022), "311941": (UNIT, 2022)}


def sheet(*rows):
    out = {1: {"A1": "NAICS17", "B1": "INDEX ITEM DESCRIPTION"}}
    for n, (code, term) in enumerate(rows, start=2):
        out[n] = {f"A{n}": code, f"B{n}": term}
    return out


def test_the_sheet_is_read_by_column_and_whitespace_is_tidied():
    rows = terms_from_sheet(sheet(("311421", "Ketchup,   canning"), ("311941", "Soy sauce")))
    assert rows == [("311421", "Ketchup, canning"), ("311941", "Soy sauce")]


def test_a_changed_header_fails_loudly():
    bad = {1: {"A1": "CODE", "B1": "TERM"}}
    with pytest.raises(ValueError, match="Unexpected header"):
        terms_from_sheet(bad)


def test_a_row_missing_a_cell_is_skipped_not_shifted():
    rows = {
        1: {"A1": "NAICS17", "B1": "INDEX ITEM DESCRIPTION"},
        2: {"B2": "orphan term with no code"},
        3: {"A3": "311421", "B3": "Ketchup"},
    }
    assert terms_from_sheet(rows) == [("311421", "Ketchup")]


def test_only_terms_for_codes_in_the_epa_file_are_kept():
    terms = [("311421", "Ketchup"), ("999999", "Not an EPA code")]
    kept = items(terms, KNOWN)
    assert [(i.category, i.term) for i in kept] == [("naics_311421", "Ketchup")]
    assert kept[0].unit == UNIT and kept[0].year == 2022


def test_terms_differing_only_in_case_are_one_term():
    terms = [("311421", "Ketchup"), ("311421", "KETCHUP"), ("311941", "Ketchup")]
    assert len(items(terms, KNOWN)) == 2  # the same word under two codes is two rows


def test_coverage_counts_what_was_dropped():
    terms = [("311421", "Ketchup"), ("311421", "Canned tomatoes"), ("999999", "x")]
    report = coverage(terms, items(terms, KNOWN))
    assert report["terms_in_file"] == 3 and report["terms_kept"] == 2
    assert report["terms_dropped"] == 1
    assert report["codes_in_file"] == 2 and report["epa_categories_with_a_term"] == 1


def test_a_second_run_has_nothing_to_embed():
    wanted = items([("311421", "Ketchup")], KNOWN)
    stored = {wanted[0].key: wanted[0].sha256}
    assert plan(wanted, stored) == []


def test_a_changed_term_or_a_new_one_is_planned():
    old = Item("naics_311421", UNIT, 2022, "Ketchup")
    new = Item("naics_311421", UNIT, 2022, "Tomato sauce")
    assert plan([old, new], {old.key: old.sha256}) == [new]
    assert plan([old], {old.key: "0" * 64}) == [old]
