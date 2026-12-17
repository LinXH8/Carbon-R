"""The held-out spend set: its worksheet, the gate that keeps it unseen, and the pool view.

The first test split was run once and seen, so it cannot be held out any more. These tests pin
the machinery that keeps the replacement honest: the new items repeat nothing from the first
set, the held-out split refuses to run until a retune has been done on the pool, and the pool
is exactly dev plus test.
"""

from datetime import date
from decimal import Decimal

import pytest

from carbon_r.models.spend_key import SpendItem, SpendKey
from carbon_r.tools import factor_match
from export_spend_key import build as build_key
from make_holdout_worksheet import DESCRIPTIONS, FIRST_ID, build
from make_spend_worksheet import DESCRIPTIONS as FIRST_SET
from make_spend_worksheet import main as make_first_worksheet


def test_the_held_out_set_has_81_items_none_already_labelled():
    assert len(DESCRIPTIONS) == 81
    assert not set(DESCRIPTIONS) & set(FIRST_SET)
    assert len(set(DESCRIPTIONS)) == len(DESCRIPTIONS)


def test_ids_continue_from_the_first_worksheet_and_every_split_is_holdout():
    rows = build()
    assert rows[0]["id"] == f"spend_{FIRST_ID:03d}" == "spend_055"
    assert rows[-1]["id"] == "spend_135"
    assert {r["split"] for r in rows} == {"holdout"}


def test_the_worksheet_suggests_no_category():
    for row in build():
        assert row["naics_code"] == row["alt_codes"] == row["note"] == ""


def test_the_worksheet_is_deterministic():
    assert build() == build()


def test_a_few_items_are_in_us_dollars():
    assert {r["currency"] for r in build()} == {"SGD", "USD"}


def test_the_first_worksheet_script_refuses_to_overwrite_the_authors_labels(tmp_path, monkeypatch):
    import make_spend_worksheet

    monkeypatch.setattr(make_spend_worksheet, "OUT_DIR", tmp_path)
    (tmp_path / "spend_items_worksheet.csv").write_text("labelled by hand")
    assert make_first_worksheet() == 1
    assert (tmp_path / "spend_items_worksheet.csv").read_text() == "labelled by hand"


# --- the gate -------------------------------------------------------------------------


def test_the_holdout_refuses_to_run_before_a_retune(monkeypatch):
    monkeypatch.setattr(factor_match, "TUNED_ON", ("dev",))
    assert "Retune" in factor_match.split_gate("holdout")


def test_the_holdout_runs_after_a_retune_on_the_pool(monkeypatch):
    monkeypatch.setattr(factor_match, "TUNED_ON", ("dev", "test"))
    assert factor_match.split_gate("holdout") is None


def test_the_holdout_is_refused_once_it_has_been_used_to_choose_anything(monkeypatch):
    monkeypatch.setattr(factor_match, "TUNED_ON", ("dev", "test", "holdout"))
    assert "no longer held out" in factor_match.split_gate("holdout")


@pytest.mark.parametrize("split", ["dev", "test", "pool"])
def test_the_other_splits_are_not_gated(split):
    assert factor_match.split_gate(split) is None


# --- the pool and the key ---------------------------------------------------------------


def item(item_id, split):
    return SpendItem(
        id=item_id,
        split=split,
        description="x",
        amount=Decimal("10.00"),
        currency="SGD",
        spent_on=date(2025, 3, 1),
        naics_code="311211",
    )


def test_the_pool_is_dev_and_test_and_never_the_holdout():
    key = SpendKey(
        labelled_by="Bank A",
        labelled_on=date(2026, 12, 16),
        label_source="test",
        items=(item("spend_001", "dev"), item("spend_002", "test"), item("spend_003", "holdout")),
    )
    assert [i.id for i in key.split("pool")] == ["spend_001", "spend_002"]
    assert [i.id for i in key.split("holdout")] == ["spend_003"]


def test_exported_holdout_rows_record_when_they_were_labelled():
    rows = [
        {
            "id": "spend_055",
            "split": "holdout",
            "description": "dried shiitake mushrooms",
            "amount": "12.00",
            "currency": "SGD",
            "spent_on": "2025-03-01",
            "naics_code": "111411",
            "alt_codes": "",
            "note": "",
        },
        {
            "id": "spend_001",
            "split": "dev",
            "description": "wheat flour",
            "amount": "12.00",
            "currency": "SGD",
            "spent_on": "2025-03-01",
            "naics_code": "311211",
            "alt_codes": "",
            "note": "",
        },
    ]
    key = build_key(rows, {"111411", "311211"}, labelled_on=date(2027, 1, 5))
    by_id = key.by_id()
    assert by_id["spend_055"].labelled_on == date(2027, 1, 5)
    assert by_id["spend_001"].labelled_on is None


def test_a_blank_holdout_label_is_refused():
    row = {k: "" for k in ("naics_code", "alt_codes", "note")} | {
        "id": "spend_055",
        "split": "holdout",
        "description": "x",
        "amount": "1.00",
        "currency": "SGD",
        "spent_on": "2025-03-01",
    }
    with pytest.raises(ValueError, match="blank"):
        build_key([row], {"311211"}, labelled_on=date(2027, 1, 5))


# --- the pre-registered retune rule -----------------------------------------------------


def summary(confidence, wrong=0, put_back=0, non_matched=0, categorisable=46, floor=0.30):
    return {
        "floor": floor,
        "confidence": confidence,
        "wrong": wrong,
        "put_back": put_back,
        "non_matched": non_matched,
        "categorisable": categorisable,
    }


def test_a_wrong_match_costs_five_and_a_put_back_costs_one():
    from eval_spend import cost

    assert cost(summary(0.91, wrong=1, put_back=2)) == 7
    assert cost(summary(0.91, put_back=3, non_matched=1)) == 8  # a vague item matched is bad


def test_exact_acceptable_and_correct_put_backs_of_vague_items_cost_nothing():
    from eval_spend import cost

    assert cost(summary(0.91)) == 0


def test_the_baseline_is_putting_back_every_categorisable_item():
    from eval_spend import baseline_cost

    assert baseline_cost(summary(0.91, categorisable=46)) == 46


def test_the_lowest_cost_wins_and_a_tie_goes_to_the_stricter_confidence():
    from eval_spend import pick

    sweep = [
        summary(0.75, wrong=2, put_back=2),  # 12
        summary(0.85, wrong=1, put_back=7),  # 12, ties with 0.75
        summary(0.91, wrong=1, put_back=7),  # 12, ties again, and is the strictest
        summary(0.95, put_back=14),  # 14
    ]
    assert pick(sweep, 0.30)["confidence"] == 0.91


def test_only_rows_at_the_fixed_floor_are_considered():
    from eval_spend import pick

    sweep = [summary(0.6, floor=0.0), summary(0.91, wrong=1, floor=0.30)]
    assert pick(sweep, 0.30)["confidence"] == 0.91


# --- the final set ----------------------------------------------------------------------


def test_the_final_set_is_81_new_items_with_a_label_source_column():
    from make_final_worksheet import DESCRIPTIONS as FINAL
    from make_final_worksheet import build as build_final

    assert len(FINAL) == 81
    assert not set(FINAL) & (set(FIRST_SET) | set(DESCRIPTIONS))
    rows = build_final()
    assert rows[0]["id"] == "spend_136" and rows[-1]["id"] == "spend_216"
    assert {r["split"] for r in rows} == {"final"}
    assert all(r["label_source"] == r["naics_code"] == "" for r in rows)


def test_a_final_row_without_a_label_source_is_refused():
    row = {
        "id": "spend_136",
        "split": "final",
        "description": "x",
        "amount": "1.00",
        "currency": "SGD",
        "spent_on": "2025-03-01",
        "naics_code": "311211",
        "alt_codes": "",
        "note": "",
        "label_source": "",
    }
    with pytest.raises(ValueError, match="label_source"):
        build_key([row], {"311211"}, labelled_on=date(2027, 1, 5))
    key = build_key([row | {"label_source": "Index"}], {"311211"}, labelled_on=date(2027, 1, 5))
    assert key.items[0].label_source == "index"
    assert key.items[0].labelled_on == date(2027, 1, 5)
