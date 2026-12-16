"""The EPA category embedding job: what gets embedded, and what a re-run skips.

`plan` is pure, so no database, key or network is needed. The point of the tests is rule 3
in CLAUDE.md: the text embedded is a category NAME, never a factor value.
"""

from embed_factor_categories import Item, items, plan
from load_epa_factors import EXPECTED_ROWS


def test_one_item_per_category_and_the_text_is_the_naics_title():
    wanted = items()
    assert len(wanted) == EXPECTED_ROWS
    cement = next(i for i in wanted if i.category == "naics_327310")
    assert cement.text == "Cement Manufacturing"


def test_no_embedded_text_contains_a_factor_value():
    # The with-margins factor for cement is 3.924; a title never carries a number like it.
    assert all(not any(ch.isdigit() for ch in i.text) for i in items())


def test_a_second_run_embeds_nothing():
    wanted = items()
    stored = {(i.category, i.unit, i.year): i.sha256 for i in wanted}
    assert plan(wanted, stored) == []


def test_a_new_or_changed_title_is_the_only_thing_re_embedded():
    wanted = items()
    stored = {(i.category, i.unit, i.year): i.sha256 for i in wanted}
    changed = wanted[0]
    stored[(changed.category, changed.unit, changed.year)] = "0" * 64
    del stored[(wanted[1].category, wanted[1].unit, wanted[1].year)]
    assert plan(wanted, stored) == [wanted[0], wanted[1]]


def test_the_hash_follows_the_text():
    a = Item("naics_1", "u", 2022, "Wheat Farming")
    b = Item("naics_1", "u", 2022, "Corn Farming")
    assert a.sha256 != b.sha256
