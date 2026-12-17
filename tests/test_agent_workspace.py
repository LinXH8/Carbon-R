"""The toolkit: handles in, values out of the session, and no value through the model.

These are the tests that hold CLAUDE.md rule 1 in place one level above
`calculate_emissions`. If a future convenience argument lets the model pass an amount or
a factor value, `test_calculate_uses_the_stored_reading_not_the_model` and the schema
test in `test_agent_toolspec.py` are the ones that should fail.
"""

import json
from decimal import Decimal

from carbon_r.agent.session import create_session
from carbon_r.agent.tools import Toolkit
from carbon_r.tools.base import ToolResult, error, no_results, ok
from conftest import ELECTRICITY_ACTIVITY, FACTOR_2024, extract_payload


def dispatch(toolkit: Toolkit, name: str, **arguments) -> ToolResult:
    return toolkit.dispatch(name, json.dumps(arguments))


# --- dispatch ---------------------------------------------------------------------


def test_unknown_tool_is_an_error_not_an_exception(toolkit):
    result = toolkit.dispatch("delete_everything", "{}")
    assert result.status == "error"
    assert "No tool named" in result.message
    assert "extract_from_document" in result.message  # tells the model what it may call


def test_malformed_json_arguments_are_an_error(toolkit):
    result = toolkit.dispatch("extract_from_document", "{document_id: doc_test")
    assert result.status == "error"
    assert "not valid JSON" in result.message


def test_arguments_of_the_wrong_shape_are_an_error(toolkit):
    assert toolkit.dispatch("extract_from_document", '["doc_test"]').status == "error"


def test_invalid_arguments_name_the_field(toolkit):
    result = dispatch(toolkit, "lookup_emission_factor", category="c", unit="u", year="soon")
    assert result.status == "error"
    assert "year" in result.message


def test_every_dispatch_is_recorded_for_the_audit(toolkit, session):
    dispatch(toolkit, "extract_from_document", document_id="doc_test")
    toolkit.dispatch("no_such_tool", "{}")
    assert [p["tool"] for p in session.tool_payloads] == ["extract_from_document", "no_such_tool"]


# --- extraction -------------------------------------------------------------------


def test_extract_addresses_documents_by_id(toolkit):
    result = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert result.status == "ok"
    assert result.data["document_id"] == "doc_test"
    assert result.data["normalised"]["consumption_kwh"] == 139600


def test_extract_refuses_an_id_not_in_the_session(toolkit):
    result = dispatch(toolkit, "extract_from_document", document_id="../../.env")
    assert result.status == "error"
    assert "No document" in result.message


def test_extract_result_drops_the_raw_printed_dump(toolkit):
    """The model gets the typed reading; it does not need the transcription twice."""
    result = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert "printed" not in result.data
    assert "request" not in result.data


def test_extract_states_the_activity_year(toolkit):
    result = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert "2025" in result.message  # period_start, not document_date


def test_extract_is_cached_per_document(session):
    calls = []

    def counting_extract(path, **_):
        calls.append(path)
        return ok(extract_payload(), "Read it.")

    toolkit = Toolkit(session, extract=counting_extract)
    dispatch(toolkit, "extract_from_document", document_id="doc_test")
    second = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert len(calls) == 1
    assert second.status == "ok"
    assert "already been read" in second.message


def test_a_failed_extraction_is_passed_through_unchanged(session):
    toolkit = Toolkit(session, extract=lambda path, **_: error("pdftoppm was not found."))
    result = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert result.status == "error"
    assert "doc_test" not in session.readings


# --- factor lookup ----------------------------------------------------------------


def test_lookup_returns_a_handle_and_stores_the_citation(toolkit, session):
    result = dispatch(
        toolkit,
        "lookup_emission_factor",
        category="electricity_grid_sg",
        unit="kg CO2 / kWh",
        year=2025,
    )
    assert result.data["factor_ref"] == "factor_1"
    assert session.factors["factor_1"]["factor"] == "0.402"
    assert "factor_1" in result.message


def test_handles_do_not_collide(toolkit):
    first = dispatch(toolkit, "lookup_emission_factor", category="c", unit="u", year=2024)
    second = dispatch(toolkit, "lookup_emission_factor", category="c", unit="u", year=2023)
    assert first.data["factor_ref"] != second.data["factor_ref"]


def test_no_results_from_the_table_is_passed_through(session):
    toolkit = Toolkit(
        session,
        extract=lambda path, **_: ok(extract_payload(), "Read it."),
        lookup=lambda *_: no_results("The newest factor is for 2024, 3 years before 2027."),
    )
    result = dispatch(toolkit, "lookup_emission_factor", category="c", unit="u", year=2027)
    assert result.status == "no_results"
    assert session.factors == {}  # nothing stored, so nothing to calculate with


# --- calculation ------------------------------------------------------------------


def _prepare(toolkit) -> None:
    dispatch(toolkit, "extract_from_document", document_id="doc_test")
    dispatch(
        toolkit,
        "lookup_emission_factor",
        category="electricity_grid_sg",
        unit="kg CO2 / kWh",
        year=2025,
    )


def calculate(toolkit, *pairs):
    """Dispatch `calculate_emissions` with (activity_ref, factor_ref) pairs."""
    return dispatch(
        toolkit,
        "calculate_emissions",
        pairs=[{"activity_ref": a, "factor_ref": f} for a, f in pairs],
    )


def test_extraction_stores_each_activity_under_its_own_handle(toolkit, session):
    """`act_1`, `act_2`, ... so a calculation can name one line without describing it."""
    result = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert [a["activity_ref"] for a in result.data["activities"]] == ["act_1"]
    assert session.activities["act_1"]["amount"] == "139600"
    assert session.activities["act_1"]["unit"] == "kWh"
    # The handles are named in the message, so the model can see what there is to do.
    assert "act_1 = 139600 kWh of electricity" in result.message


def test_a_two_product_document_stores_two_activities(fuel_toolkit, session):
    """The case the pairs-based calculation exists for."""
    result = dispatch(fuel_toolkit, "extract_from_document", document_id="doc_test")
    assert [a["activity_ref"] for a in result.data["activities"]] == ["act_1", "act_2"]
    assert {session.activities[h]["kind"] for h in ("act_1", "act_2")} == {"diesel", "petrol"}


def test_calculate_uses_the_stored_reading_not_the_model(toolkit):
    """139600 kWh x 0.402 = 56119.2 kg. Neither number came through the model."""
    _prepare(toolkit)
    result = calculate(toolkit, ("act_1", "factor_1"))
    assert result.status == "ok"
    assert Decimal(result.data["kg_co2e"]) == Decimal("56119.200")
    line = result.data["lines"][0]
    assert line["activity"]["amount"] == "139600"
    assert line["factor"]["factor"] == "0.402"


def test_two_activities_in_one_call_produce_a_total_no_model_computed(fuel_toolkit):
    """156.79 L diesel and 116.79 L petrol, each with its own DESNZ factor.

    Computed by an independent integer route, so the expectation does not come from the
    code under test:

        156.79 x 2.66155 = 15679 x 266155 / 10^7 = 4,173,044,245 / 10^7 = 417.3044245
        116.79 x 2.35372 = 11679 x 235372 / 10^7 = 2,748,909,588 / 10^7 = 274.8909588
                                                         total = 692.1953833
    """
    dispatch(fuel_toolkit, "extract_from_document", document_id="doc_test")
    dispatch(
        fuel_toolkit,
        "lookup_emission_factor",
        category="fuel_diesel",
        unit="kg CO2e / litres",
        year=2026,
    )
    dispatch(
        fuel_toolkit,
        "lookup_emission_factor",
        category="fuel_petrol",
        unit="kg CO2e / litres",
        year=2026,
    )
    result = calculate(fuel_toolkit, ("act_1", "factor_1"), ("act_2", "factor_2"))

    assert result.status == "ok"
    assert Decimal(result.data["kg_co2e_exact"]) == Decimal("692.1953833")
    assert len(result.data["lines"]) == 2
    assert result.data["disclosures"]["non_singapore_factor"] is True


def test_calculate_returns_the_disclosure_sentences(toolkit):
    _prepare(toolkit)
    result = calculate(toolkit, ("act_1", "factor_1"))
    sentences = " ".join(result.data["required_disclosures"])
    assert "not assured" in sentences
    assert "not from the activity year" in sentences  # FACTOR_2024 is a substitution
    assert "marked estimated" not in sentences  # this reading is actual


def test_calculate_refuses_an_unknown_factor_handle(toolkit):
    _prepare(toolkit)
    result = calculate(toolkit, ("act_1", "factor_9"))
    assert result.status == "error"
    assert result.data is None
    assert "lookup_emission_factor" in result.message


def test_calculate_refuses_an_unknown_activity_handle(toolkit):
    _prepare(toolkit)
    result = calculate(toolkit, ("act_9", "factor_1"))
    assert result.status == "error"
    assert "extract_from_document" in result.message


def test_one_unresolvable_handle_fails_the_whole_call(fuel_toolkit):
    """No partial total: the lines that resolved are not calculated either.

    A total over the resolvable lines would be short, and nothing on its face would say
    so - the same reason `tools/calculate.py` is all-or-nothing about the arithmetic.
    """
    dispatch(fuel_toolkit, "extract_from_document", document_id="doc_test")
    dispatch(
        fuel_toolkit,
        "lookup_emission_factor",
        category="fuel_diesel",
        unit="kg CO2e / litres",
        year=2026,
    )
    result = calculate(fuel_toolkit, ("act_1", "factor_1"), ("act_2", "factor_7"))
    assert result.status == "error"
    assert result.data is None
    assert "line 2" in result.message


def test_every_unresolvable_handle_is_named_in_one_message(toolkit):
    _prepare(toolkit)
    result = calculate(toolkit, ("act_8", "factor_8"))
    assert "act_8" in result.message
    assert "factor_8" in result.message


def test_calculate_refuses_a_document_that_was_never_read(toolkit):
    dispatch(
        toolkit,
        "lookup_emission_factor",
        category="electricity_grid_sg",
        unit="kg CO2 / kWh",
        year=2025,
    )
    result = calculate(toolkit, ("act_1", "factor_1"))
    assert result.status == "error"
    assert "extract_from_document" in result.message


def test_no_pairs_is_refused(toolkit):
    _prepare(toolkit)
    result = dispatch(toolkit, "calculate_emissions", pairs=[])
    assert result.status == "error"


def test_extraction_says_so_when_no_activity_was_read(session):
    """An empty activity list leaves nothing to calculate, and says that at extraction."""
    payload = extract_payload(activities=[])
    payload["normalised"]["consumption_kwh"] = None
    toolkit = Toolkit(
        session,
        extract=lambda path, **_: ok(payload, "Read it, mostly."),
        lookup=lambda *_: ok({"factor": dict(FACTOR_2024), "is_non_singapore": False}, "0.402."),
    )
    result = dispatch(toolkit, "extract_from_document", document_id="doc_test")
    assert result.status == "ok"
    assert result.data["activities"] == []
    assert "nothing to calculate" in result.message
    assert "ask the user" in result.message
    assert session.activities == {}


def test_an_estimated_reading_reaches_the_disclosures(session):
    payload = extract_payload(
        activities=[{**ELECTRICITY_ACTIVITY, "is_estimated": True}],
    )
    payload["normalised"]["is_estimated_reading"] = True
    toolkit = Toolkit(
        session,
        extract=lambda path, **_: ok(payload, "Read it."),
        lookup=lambda *_: ok({"factor": dict(FACTOR_2024), "is_non_singapore": False}, "0.402."),
    )
    _prepare(toolkit)
    result = calculate(toolkit, ("act_1", "factor_1"))
    assert result.data["disclosures"]["estimated_reading"] is True
    assert any("marked estimated" in s for s in result.data["required_disclosures"])


def test_a_split_bill_names_each_activitys_year(session):
    """A bill across 31 December reads as two activities, each with its own year."""
    halves = [
        {**ELECTRICITY_ACTIVITY, "amount": "4645", "factor_year": 2023},
        {**ELECTRICITY_ACTIVITY, "amount": "4355", "factor_year": 2024},
    ]

    def fake_extract(path, **_):
        return ok(extract_payload(activities=halves), "Read elec_101.pdf.")

    kit = Toolkit(session, extract=fake_extract)
    result = dispatch(kit, "extract_from_document", document_id="doc_test")
    assert "act_1 = 4645 kWh of electricity in 2023" in result.message
    assert "act_2 = 4355 kWh of electricity in 2024" in result.message
    assert "one factor per year (2023, 2024)" in result.message


# --- spend-based Scope 3 tools (Tier 3 Block 2) -----------------------------------------
#
# The matcher suggests and a person confirms. Nothing is stored, and no figure can exist, for an
# item the user has not confirmed a category for.


def _suggested(categories=("naics_311211", "naics_311212", "naics_311111")):
    from carbon_r.tools.base import no_results

    return no_results(
        "Suggested categories, awaiting the user's confirmation",
        {
            "awaiting_confirmation": True,
            "suggestions": [{"category": c, "title": c, "reason": "fits"} for c in categories[:3]],
            "needs_to_know": None,
            "candidates": [{"category": c} for c in categories],
        },
    )


def _confirmed(category="naics_311211"):
    from carbon_r.tools.base import ok as _ok

    return _ok(
        {
            "chosen_category": category,
            "confirmed_by_user": True,
            "factor": {"category": category, "factor": "0.55"},
        },
        "categorised, confirmed by the user",
    )


def _spend_kit(session, *, suggest=None, confirm=None, spend=None, logged=None):
    from carbon_r.tools.base import ok as _ok

    def log(session_id, description, result, **context):
        if logged is not None:
            logged.append((session_id, description, result.status, context))
        return _ok({}, "logged")

    return Toolkit(
        session,
        suggest=suggest or (lambda description: _suggested()),
        confirm=confirm or (lambda description, category, offered: _confirmed(category)),
        spend=spend or (lambda *a, **k: _ok({}, "x")),
        log_spend=log,
    )


def _spend_ok(description, amount, currency, spent_on):
    from carbon_r.tools.base import ok as _ok

    activity = {
        "kind": "purchased_goods_services",
        "amount": "750.00",
        "unit": "USD",
        "source_field": "spend: flour",
    }
    return _ok({"activity": activity, "fx": {"rate": "0.75"}}, "S$ to US$")


SPEND_ARGS = (
    '{"description": "flour", "amount": "1000", "currency": "SGD", "spent_on": "2025-03-03"}'
)
CONFIRM_ARGS = SPEND_ARGS[:-1] + ', "confirmed_category": "naics_311211"}'


def test_the_first_call_only_suggests_and_stores_nothing():
    session = create_session()
    kit = _spend_kit(session, spend=_spend_ok)
    result = kit.dispatch("match_spend_item", SPEND_ARGS)
    assert result.status == "no_results"
    assert result.data["awaiting_confirmation"] is True
    assert session.activities == {} and session.factors == {}


def test_the_candidates_offered_are_remembered_for_the_description():
    session = create_session()
    _spend_kit(session).dispatch("match_spend_item", SPEND_ARGS)
    assert session.offered["flour"] == ["naics_311211", "naics_311212", "naics_311111"]


def test_a_confirmed_spend_is_stored_under_handles_the_calculation_can_use():
    session = create_session()
    kit = _spend_kit(session, spend=_spend_ok)
    kit.dispatch("match_spend_item", SPEND_ARGS)
    result = kit.dispatch("match_spend_item", CONFIRM_ARGS)
    assert result.status == "ok"
    ref, factor_ref = result.data["activity_ref"], result.data["factor_ref"]
    assert session.activities[ref]["unit"] == "USD"
    assert session.activities[ref]["document_id"] == "spend_item"
    assert session.factors[factor_ref]["category"] == "naics_311211"
    assert result.data["confirmed_by_user"] is True


def test_a_confirmation_before_any_suggestion_is_refused():
    """The agent cannot confirm a category the user was never shown."""
    session = create_session()
    result = _spend_kit(session, spend=_spend_ok).dispatch("match_spend_item", CONFIRM_ARGS)
    assert result.status == "error"
    assert "without confirmed_category first" in result.message
    assert session.activities == {} and session.factors == {}


def test_a_category_that_was_not_offered_is_refused_by_the_confirm_step():
    from carbon_r.tools.factor_suggest import confirm_factor_category

    result = confirm_factor_category("flour", "naics_999999", ["naics_311211"])
    assert result.status == "error"
    assert "not one of the categories offered" in result.message


def test_the_offered_list_is_what_the_confirm_step_is_given():
    session = create_session()
    seen: list = []

    def confirm(description, category, offered):
        seen.append(list(offered))
        return _confirmed(category)

    kit = _spend_kit(session, confirm=confirm, spend=_spend_ok)
    kit.dispatch("match_spend_item", SPEND_ARGS)
    kit.dispatch("match_spend_item", CONFIRM_ARGS)
    assert seen == [["naics_311211", "naics_311212", "naics_311111"]]


def test_the_description_is_matched_ignoring_case_and_spacing():
    session = create_session()
    kit = _spend_kit(session, spend=_spend_ok)
    kit.dispatch("match_spend_item", SPEND_ARGS.replace('"flour"', '"  Flour "'))
    assert kit.dispatch("match_spend_item", CONFIRM_ARGS).status == "ok"


def test_a_conversion_failure_after_confirmation_stores_nothing():
    from carbon_r.tools.base import error as _error

    session = create_session()
    kit = _spend_kit(session, spend=lambda *a, **k: _error("no FX rate"))
    kit.dispatch("match_spend_item", SPEND_ARGS)
    assert kit.dispatch("match_spend_item", CONFIRM_ARGS).status == "error"
    assert session.activities == {} and session.factors == {}


def test_each_step_is_logged_with_whether_it_was_a_confirmation():
    session = create_session()
    logged: list = []
    kit = _spend_kit(session, spend=_spend_ok, logged=logged)
    kit.dispatch("match_spend_item", SPEND_ARGS)
    kit.dispatch("match_spend_item", CONFIRM_ARGS)
    assert [entry[3]["confirmed"] for entry in logged] == [False, True]
    assert [entry[2] for entry in logged] == ["no_results", "ok"]


def test_the_log_records_the_session_and_the_users_amount():
    session = create_session()
    logged: list = []
    kit = _spend_kit(session, spend=_spend_ok, logged=logged)
    kit.dispatch("match_spend_item", SPEND_ARGS)
    session_id, description, status, context = logged[0]
    assert session_id == session.session_id and description == "flour"
    assert context["amount"] == Decimal("1000") and context["currency"] == "SGD"


def test_a_log_failure_never_changes_the_answer():
    from carbon_r.tools.base import error as _error

    session = create_session()
    kit = Toolkit(
        session,
        suggest=lambda d: _suggested(),
        confirm=lambda d, c, o: _confirmed(c),
        spend=_spend_ok,
        log_spend=lambda *a, **k: _error("db down"),
    )
    kit.dispatch("match_spend_item", SPEND_ARGS)
    assert kit.dispatch("match_spend_item", CONFIRM_ARGS).status == "ok"


def test_a_bad_amount_or_date_is_an_error_not_a_guess():
    kit = _spend_kit(create_session(), spend=_spend_ok)
    bad_amount = SPEND_ARGS.replace('"1000"', '"S$1,000"')
    bad_date = SPEND_ARGS.replace("2025-03-03", "last Tuesday")
    assert kit.dispatch("match_spend_item", bad_amount).status == "error"
    assert kit.dispatch("match_spend_item", bad_date).status == "error"


def test_allocation_needs_a_calculation_the_session_holds():
    kit = _spend_kit(create_session())
    result = kit.dispatch(
        "allocate_scope3",
        '{"calculation_ref": "calc_9", "contract_revenue_sgd": "1", '
        '"total_revenue_sgd": "2", "share_source": "user"}',
    )
    assert result.status == "error" and "calc_9" in result.message


def test_allocation_carries_the_calculations_disclosures():
    session = create_session()
    session.calculations["calc_1"] = {
        "scopes": [3],
        "kg_co2e": "399.000",
        "kg_co2e_exact": "399",
        "disclosures": {"spend_based": True, "dollar_year_unadjusted": True, "not_assured": True},
    }
    kit = _spend_kit(session)
    result = kit.dispatch(
        "allocate_scope3",
        '{"calculation_ref": "calc_1", "contract_revenue_sgd": "40000", '
        '"total_revenue_sgd": "160000", "share_source": "user"}',
    )
    assert result.status == "ok"
    assert result.data["allocated_kg_co2e"] == "99.750"
    assert any("spend-based" in s for s in result.data["required_disclosures"])
