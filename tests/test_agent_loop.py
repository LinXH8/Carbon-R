"""The loop: bounded, exception-free, and honest when it cannot finish.

The provider is a fake that replays scripted turns, so the whole loop - tool dispatch,
the workspace, the turn budget, the audit - runs with no API key and no network.
"""

from openai import APIConnectionError

from carbon_r.agent.loop import run_agent
from carbon_r.agent.prompt import SYSTEM_PROMPT
from conftest import call, fake_client

ANSWER = (
    "Scope 2 emissions are 56,119.2 kg CO2e (56.1192 tonnes): 139,600 kWh x 0.402 "
    "kg CO2 / kWh, location-based, activity-based. Factor: EMA, Singapore Energy "
    "Statistics 2025, Table 2.4, 2024 - no 2025 factor is published yet, so the 2024 "
    "one was used. These estimates are not assured."
)

FULL_SEQUENCE = (
    call("extract_from_document", document_id="doc_test"),
    call(
        "lookup_emission_factor",
        category="electricity_grid_sg",
        unit="kg CO2 / kWh",
        year=2025,
    ),
    call("calculate_emissions", pairs=[{"activity_ref": "act_1", "factor_ref": "factor_1"}]),
    ANSWER,
)


def test_the_normal_sequence_produces_a_cited_answer(session, toolkit):
    run = run_agent(
        session,
        "What are the Scope 2 emissions?",
        client=fake_client(*FULL_SEQUENCE),
        model="m",
        toolkit=toolkit,
    )

    assert run.stopped_reason == "completed"
    assert run.turns_used == 4
    assert [c.tool for c in run.tool_calls] == [
        "extract_from_document",
        "lookup_emission_factor",
        "calculate_emissions",
    ]
    assert all(c.status == "ok" for c in run.tool_calls)
    assert run.unverified_figures == []
    assert "56,119.2" in run.reply


def test_the_system_prompt_is_sent_every_turn(session, toolkit):
    client = fake_client(*FULL_SEQUENCE)
    run_agent(session, "question", client=client, model="m", toolkit=toolkit)
    assert len(client.responses.requests) == 4
    for request in client.responses.requests:
        assert request["instructions"] == SYSTEM_PROMPT
        assert {t["name"] for t in request["tools"]} == {
            "extract_from_document",
            "lookup_emission_factor",
            "calculate_emissions",
            "search_methodology",
            "search_peer_disclosures",
            "lookup_peer_disclosure",
            "match_spend_item",
            "allocate_scope3",
            "build_report",
            "draft_questionnaire",
        }


def test_tool_output_is_fed_back_against_the_call_id(session, toolkit):
    client = fake_client(*FULL_SEQUENCE)
    run_agent(session, "question", client=client, model="m", toolkit=toolkit)
    last_input = client.responses.requests[-1]["input"]
    outputs = [i for i in last_input if i.get("type") == "function_call_output"]
    assert len(outputs) == 3
    assert all(o["call_id"] == "call_1" for o in outputs)
    assert '"status":"ok"' in outputs[-1]["output"]


def test_a_second_turn_keeps_the_conversation(session, toolkit):
    run_agent(session, "first", client=fake_client(*FULL_SEQUENCE), model="m", toolkit=toolkit)
    before = len(session.history)
    run_agent(session, "and in tonnes?", client=fake_client(ANSWER), model="m", toolkit=toolkit)
    assert len(session.history) > before
    assert session.history[0]["content"] == "first"


def test_quoting_the_users_question_back_is_not_flagged(session, toolkit):
    """The user's messages in this session, earlier turns included, are a quote source."""
    asked = "Where is the best Hainanese chicken rice?"
    run_agent(session, asked, client=fake_client("I cannot say."), model="m", toolkit=toolkit)
    reply = 'I cannot rank "best Hainanese chicken rice" or say "which stall is cheapest".'
    run = run_agent(session, "Why not?", client=fake_client(reply), model="m", toolkit=toolkit)
    assert run.unverified_quotes == ["which stall is cheapest"]


def test_the_servers_document_context_is_not_the_users_words(session, toolkit):
    """The model reads the context; a reply quoting it gets no pass as the user's text."""
    context = "\n\n[No documents have been uploaded in this session.]"
    reply = 'You said "No documents have been uploaded in this session."'
    client = fake_client(reply)
    run = run_agent(session, "Scope 2?", context=context, client=client, model="m", toolkit=toolkit)
    assert session.history[0]["content"] == "Scope 2?" + context  # what the model was sent
    assert session.user_messages == ["Scope 2?"]
    assert run.unverified_quotes == ["No documents have been uploaded in this session."]


# --- the guards -------------------------------------------------------------------


def test_the_turn_budget_is_enforced(session, toolkit):
    """A model that keeps calling tools is stopped, and says so without a figure."""
    forever = [call("extract_from_document", document_id="doc_test") for _ in range(20)]
    run = run_agent(
        session, "question", client=fake_client(*forever), model="m", toolkit=toolkit, max_turns=4
    )

    assert run.stopped_reason == "max_turns"
    assert run.turns_used == 4
    assert "ran out of steps" in run.reply
    assert "4 of 4" in run.reply
    assert run.unverified_figures == []


def test_a_run_that_establishes_nothing_says_nothing(session, toolkit):
    run = run_agent(
        session,
        "question",
        client=fake_client(*[call("no_such_tool") for _ in range(5)]),
        model="m",
        toolkit=toolkit,
        max_turns=2,
    )
    assert run.stopped_reason == "max_turns"
    assert "nothing was established" in run.reply


def test_an_unknown_tool_costs_a_turn_not_the_request(session, toolkit):
    run = run_agent(
        session,
        "question",
        client=fake_client(call("lookup_the_answer"), ANSWER),
        model="m",
        toolkit=toolkit,
    )
    assert run.stopped_reason == "completed"
    assert run.tool_calls[0].status == "error"


def test_a_provider_failure_is_reported_not_raised(session, toolkit):
    failure = APIConnectionError(request=None)  # type: ignore[arg-type]
    run = run_agent(session, "question", client=fake_client(failure), model="m", toolkit=toolkit)
    assert run.stopped_reason == "provider_error"
    assert "could not reach the model provider" in run.reply
    assert run.tool_calls == []


def test_a_no_results_tool_result_reaches_the_model(session, toolkit):
    """The loop does not decide what a gap means; it hands it back and lets the agent speak."""
    client = fake_client(
        call("calculate_emissions", pairs=[{"activity_ref": "act_1", "factor_ref": "factor_1"}]),
        "I could not calculate that: the document has not been read yet.",
    )
    run = run_agent(session, "question", client=client, model="m", toolkit=toolkit)
    assert run.tool_calls[0].status == "error"
    assert "could not calculate" in run.reply


# --- the audit, wired in ----------------------------------------------------------


def test_an_invented_figure_is_flagged(session, toolkit):
    invented = "Your annual emissions will be about 673,430 kg CO2e."
    run = run_agent(
        session,
        "question",
        client=fake_client(*FULL_SEQUENCE[:3], invented),
        model="m",
        toolkit=toolkit,
    )
    assert run.unverified_figures == ["673,430"]


def test_every_run_has_its_own_run_id(session, toolkit):
    first = run_agent(session, "q", client=fake_client(*FULL_SEQUENCE), model="m", toolkit=toolkit)
    second = run_agent(session, "q", client=fake_client(*FULL_SEQUENCE), model="m", toolkit=toolkit)
    assert len(first.run_id) == 32 and first.run_id != second.run_id


# --- the peer caveat, attached in code (Part B 2b) ----------------------------------------


def _peer_toolkit(session):
    from carbon_r.agent.tools import Toolkit
    from carbon_r.tools.base import no_results

    def fake_lookup_peers(*_, **__):
        return no_results("Carbon R holds no verified figure for Keppel.", {})

    return Toolkit(session, lookup_peers=fake_lookup_peers)


def test_a_peer_answer_carries_the_caveat_whatever_the_model_wrote(session):
    from carbon_r.tools.peer import PEER_CAVEAT

    run = run_agent(
        session,
        "What were Keppel's Scope 1 emissions?",
        client=fake_client(
            call("lookup_peer_disclosure", company="Keppel", scope="1"),
            "Carbon R holds no verified figure for Keppel's Scope 1.",
        ),
        model="m",
        toolkit=_peer_toolkit(session),
    )
    assert run.reply.startswith("Carbon R holds no verified figure for Keppel's Scope 1.")
    assert run.reply.endswith(PEER_CAVEAT)
    assert "self-reported" in run.reply and "not assured" in run.reply


def test_the_audit_reads_the_models_words_not_the_attached_caveat(session):
    run = run_agent(
        session,
        "q",
        client=fake_client(
            call("lookup_peer_disclosure", company="Keppel", scope="1"),
            "No verified figure is held.",
        ),
        model="m",
        toolkit=_peer_toolkit(session),
    )
    # The caveat's dates ("1 Apr to 31 Mar") are code's words, not the model's.
    assert run.unverified_figures == [] and run.unverified_quotes == []


def test_an_answer_with_no_peer_tool_carries_no_peer_caveat(session, toolkit):
    run = run_agent(session, "q", client=fake_client(*FULL_SEQUENCE), model="m", toolkit=toolkit)
    assert "self-reported" not in run.reply and run.reply == ANSWER


# --- a flagged reply is shown with its warning, and logged (Part B 2b follow-ups) ----------


def test_a_flagged_reply_carries_a_warning_and_is_logged(session, toolkit, caplog):
    invented = "Your annual emissions will be about 673,430 kg CO2e."
    with caplog.at_level("WARNING", logger="carbon_r.agent"):
        run = run_agent(
            session, "q", client=fake_client(*FULL_SEQUENCE[:3], invented), model="m",
            toolkit=toolkit,
        )  # fmt: skip
    assert run.reply == invented  # shown as written, not blocked or rewritten
    assert len(run.warnings) == 1 and "673,430" in run.warnings[0]
    assert f"run_id={run.run_id} audit=flagged figures=1" in caplog.text


def test_a_clean_reply_has_no_warning_and_logs_none(session, toolkit, caplog):
    with caplog.at_level("WARNING", logger="carbon_r.agent"):
        run = run_agent(session, "q", client=fake_client(*FULL_SEQUENCE), model="m",
                        toolkit=toolkit)  # fmt: skip
    assert run.warnings == [] and "audit=flagged" not in caplog.text


def test_verified_by_hand_needs_this_turns_lookup(session):
    from carbon_r.agent.tools import Toolkit
    from carbon_r.tools.base import ok

    def lookup(*_, **__):
        return ok(
            {"figures": [{"figure_printed": "7.7", "printed_page": 134}]}, "1 verified figure."
        )

    claim = "Bank A's Scope 1 is 7.7 thousand tCO2e, on p. 134, verified by hand against that page."
    kit = Toolkit(session, lookup_peers=lookup)
    first = run_agent(
        session,
        "q",
        client=fake_client(call("lookup_peer_disclosure", company="UOB", scope="1"), claim),
        model="m",
        toolkit=kit,
    )
    assert first.unsupported_hand_verification == [] and first.warnings == []
    # The next turn makes the same claim with no lookup of its own: the session still holds
    # the earlier result, but the claim is read against this turn's tools only.
    second = run_agent(session, "again?", client=fake_client(claim), model="m", toolkit=kit)
    assert second.unsupported_hand_verification == [claim]
    assert any("verified by hand" in w for w in second.warnings)


def test_an_answer_after_a_failed_search_must_say_so(session):
    from carbon_r.agent.tools import Toolkit
    from carbon_r.tools.base import no_results

    def search(*_, **__):
        return no_results("The passages found do not answer this.", {"refusal_level": "generation"})

    kit = Toolkit(session, search_peers=search)
    silent = run_agent(
        session,
        "q",
        client=fake_client(
            call("search_peer_disclosures", question="q", company="UOB"),
            "UOB reports Scope 2 on both bases.",
        ),
        model="m",
        toolkit=kit,
    )
    assert silent.no_results_unstated == ["search_peer_disclosures"]
    said = run_agent(
        session,
        "q",
        client=fake_client(
            call("search_peer_disclosures", question="q", company="UOB"),
            "The UOB passages found do not answer the question.",
        ),
        model="m",
        toolkit=kit,
    )
    assert said.no_results_unstated == [] and said.warnings == []


# --- whether a figure was expected: the page's "No figure was calculated" note -------------


def test_a_plain_question_expects_no_figure(toolkit):
    from carbon_r.agent.session import Session

    empty = Session(session_id="sess_plain")  # nothing uploaded
    run = run_agent(empty, "What is Scope 2?", client=fake_client("Scope 2 is ..."), model="m",
                    toolkit=toolkit)  # fmt: skip
    assert run.figure_expected is False and run.figures == []


def test_an_uploaded_document_expects_a_figure_even_when_none_came_back(session, toolkit):
    run = run_agent(session, "Hello?", client=fake_client("Hello."), model="m", toolkit=toolkit)
    assert run.figure_expected is True and run.figures == []


def test_a_turn_on_the_calculation_path_expects_a_figure(toolkit):
    from carbon_r.agent.session import Session

    empty = Session(session_id="sess_factor")
    run = run_agent(
        empty, "What is the 2025 grid factor?",
        client=fake_client(FULL_SEQUENCE[1], "No factor."), model="m", toolkit=toolkit,
    )  # fmt: skip
    assert run.figure_expected is True


def test_a_full_calculation_expects_a_figure_and_has_one(session, toolkit):
    run = run_agent(session, "q", client=fake_client(*FULL_SEQUENCE), model="m", toolkit=toolkit)
    assert run.figure_expected is True and run.figures
