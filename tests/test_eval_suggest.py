"""The suggest eval's scoring: M1 to M3 are computed as the committed criteria define them."""

from eval_suggest import accepted, groups, score, verdict


def row(
    label="naics_311421",
    alts=(),
    suggested=("naics_311421",),
    default="naics_311421",
    needs=None,
    source=None,
    cites=False,
    candidates=("naics_311421",),
):
    return {
        "id": "spend_001",
        "label": label,
        "alt_labels": list(alts),
        "label_source": source,
        "note_cites_index": cites,
        "suggested": list(suggested),
        "default": default,
        "needs_to_know": needs,
        "candidates": [{"category": c} for c in candidates],
    }


def test_m1_counts_an_accepted_code_anywhere_among_the_suggestions():
    rows = [
        row(suggested=("naics_000001", "naics_311421")),  # label is second: covered
        row(suggested=("naics_000001",)),  # not covered
        row(alts=("naics_311941",), suggested=("naics_311941",)),  # an accepted alternate
    ]
    s = score(rows)
    assert (s["m1_covered"], s["categorisable"], s["m1"]) == (2, 3, 0.6667)


def test_m2_is_the_defaults_accuracy_where_a_default_was_shown():
    rows = [
        row(),  # default right
        row(default="naics_000001"),  # default wrong
        row(default="naics_000002"),  # default wrong
        row(default=None, needs="Which kind?"),  # asked: no default, so not in the denominator
    ]
    s = score(rows)
    assert (s["items_with_default"], s["m2_default_right"], s["m2"]) == (3, 1, 0.3333)
    assert s["categorisable_asked_a_question"] == 1


def test_m3_needs_no_default_for_a_vague_item():
    asked = row(label=None, suggested=(), default=None, needs="What was bought?")
    silent = row(label=None, suggested=("naics_311421",), default="naics_311421")
    s = score([asked, silent, silent])
    assert (s["vague"], s["m3_asked"], s["m3"]) == (3, 1, 0.3333)


def test_a_vague_item_with_a_question_but_also_a_default_is_not_asked():
    both = row(label=None, default="naics_311421", needs="Which kind?")
    assert score([both])["m3_asked"] == 0


def test_vague_items_are_not_counted_in_m1():
    assert score([row(label=None, suggested=("naics_311421",))])["categorisable"] == 0


def test_an_empty_denominator_is_none_not_zero():
    s = score([row()])
    assert s["m3"] is None
    assert score([])["m1"] is None


def test_the_candidates_ceiling_is_reported_separately():
    s = score([row(suggested=(), candidates=("naics_311421",)), row(candidates=("naics_000001",))])
    assert s["candidates_hold_an_accepted_code"] == 1


def test_accepted_includes_the_label_and_its_alternates_only():
    assert accepted(row(alts=("naics_311941",))) == {"naics_311421", "naics_311941"}
    assert accepted(row(label=None)) == set()


def test_results_are_split_by_where_the_label_came_from():
    rows = [row(source="index"), row(source="own"), row(source="own")]
    g = groups(rows)
    assert {k: len(v) for k, v in g.items()} == {
        "all": 3,
        "label_source=index": 1,
        "label_source=own": 2,
    }


def test_items_without_a_label_source_fall_back_to_whether_the_note_cites_the_index():
    g = groups([row(cites=True), row(cites=False)])
    assert len(g["note cites the index"]) == 1 and len(g["note does not cite the index"]) == 1


def test_the_verdict_applies_the_committed_thresholds():
    ok = {"m1": 0.85, "m2": 0.75, "m3": 0.80}
    assert verdict(ok) == {"m1_met": True, "m3_met": True, "m2_default_good": True}
    short = {"m1": 0.849, "m2": 0.9, "m3": 0.799}
    assert verdict(short) == {"m1_met": False, "m3_met": False, "m2_default_good": True}
    assert verdict({"m1": None, "m2": None, "m3": None})["m1_met"] is False
