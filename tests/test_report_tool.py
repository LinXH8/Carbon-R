"""`build_report` as the agent uses it: labels in, a saved report out, no figure through the model.

139,600 kWh x 0.402 kg CO2/kWh = 56,119.2 kg (computed by hand; the same bill the workspace
tests use). No database: the write is replaced, and `build_rows` is checked on its own.
"""

import json
from decimal import Decimal

from carbon_r.agent.toolspec import ARG_MODELS, BuildReportArgs, schema_for
from carbon_r.report_log import build_rows
from carbon_r.report_pdf import report_html
from carbon_r.tools.base import error, ok


def dispatch(toolkit, name, **arguments):
    return toolkit.dispatch(name, json.dumps(arguments))


def _calculated(toolkit):
    dispatch(toolkit, "extract_from_document", document_id="doc_test")
    dispatch(
        toolkit,
        "lookup_emission_factor",
        category="electricity_grid_sg",
        unit="kg CO2 / kWh",
        year=2025,
    )
    dispatch(
        toolkit,
        "calculate_emissions",
        pairs=[{"activity_ref": "act_1", "factor_ref": "factor_1"}],
    )


def _fake_save(report_id=7):
    saved = []

    def save(session_id, report):
        saved.append((session_id, report))
        return ok({"report_id": report_id}, f"Saved report {report_id}.")

    return save, saved


def test_a_report_is_built_from_the_sessions_calculations(toolkit, session):
    toolkit._save_report, saved = _fake_save()
    _calculated(toolkit)
    result = dispatch(toolkit, "build_report", company_name="Makan Mates", period_start=None)
    assert result.status == "ok"
    assert Decimal(result.data["total_kg_co2e"]) == Decimal("56119.200")
    assert result.data["kg_co2e_by_scope"] == {"2": "56119.200"}
    item = result.data["items"][0]
    assert (item["document_id"], item["document_name"], item["source_page"]) == (
        "doc_test",
        "elec_001.pdf",
        1,
    )
    assert result.data["saved"] is True and result.data["report_id"] == 7
    assert saved[0][0] == "sess_test"
    assert session.report is result.data or session.report == result.data


def test_the_tax_note_says_scope_2_alone_is_not_taxed(toolkit):
    toolkit._save_report, _ = _fake_save()
    _calculated(toolkit)
    data = dispatch(toolkit, "build_report").data
    assert data["tax_note"]["reaches_threshold"] is False
    assert data["tax_note"]["scope1_tonnes_co2e"] == "0.000"


def test_a_failed_save_still_returns_the_report_and_says_so(toolkit):
    toolkit._save_report = lambda *_: error("The report was not saved: no database")
    _calculated(toolkit)
    result = dispatch(toolkit, "build_report")
    assert result.status == "ok"
    assert result.data["saved"] is False and result.data["report_id"] is None
    assert "not saved" in result.message


def test_nothing_calculated_is_no_results_and_nothing_is_saved(toolkit):
    toolkit._save_report, saved = _fake_save()
    result = dispatch(toolkit, "build_report")
    assert result.status == "no_results"
    assert saved == []


def test_the_report_carries_the_required_disclosures(toolkit):
    toolkit._save_report, _ = _fake_save()
    _calculated(toolkit)
    sentences = dispatch(toolkit, "build_report").data["required_disclosures"]
    assert any("assur" in s.lower() for s in sentences)


def test_the_tool_takes_labels_only_no_figure():
    properties = schema_for(ARG_MODELS["build_report"])["properties"]
    assert set(properties) == {"company_name", "period_start", "period_end"}
    assert BuildReportArgs.model_config["extra"] == "forbid"


def test_a_figure_argument_is_refused(toolkit):
    result = dispatch(toolkit, "build_report", total_kg_co2e="1")
    assert result.status == "error"


def test_rows_for_the_database_snapshot_every_line(toolkit):
    toolkit._save_report, _ = _fake_save()
    _calculated(toolkit)
    report = dispatch(toolkit, "build_report", company_name="Makan Mates").data
    head, items = build_rows("sess_test", report)
    assert head["company_name"] == "Makan Mates"
    assert head["total_kg_co2e"] == Decimal("56119.200")
    assert len(items) == 1
    assert items[0]["factor_category"] == "electricity_grid_sg"
    assert items[0]["factor_year"] == 2024  # the year used, after the substitution
    assert items[0]["kg_co2e"] == Decimal("56119.200")


def test_the_pdf_page_shows_every_lines_source_and_escapes_values(toolkit):
    toolkit._save_report, _ = _fake_save()
    _calculated(toolkit)
    report = dispatch(toolkit, "build_report", company_name="A <b>&</b> Co").data
    html = report_html(report)
    assert "A &lt;b&gt;&amp;&lt;/b&gt; Co" in html and "<b>&</b>" not in html
    assert "elec_001.pdf, page 1" in html
    assert "Energy Market Authority (EMA), 2024 (asked for 2025)" in html
    assert "56,119.200 kg CO2e" in html  # grouped for a reader
    assert "does not apply" in html


# --- the PDF route ----------------------------------------------------------------


def test_the_pdf_route_serves_the_sessions_report(toolkit, session):
    import pytest
    from fastapi.testclient import TestClient

    from carbon_r.main import app

    toolkit._save_report, _ = _fake_save()
    _calculated(toolkit)
    dispatch(toolkit, "build_report", company_name="Makan Mates")
    from carbon_r.agent.session import _SESSIONS

    _SESSIONS[session.session_id] = session
    response = TestClient(app).get(f"/report/{session.session_id}.pdf")
    if response.status_code == 500:  # WeasyPrint's native libraries are not installed here
        pytest.skip("WeasyPrint cannot render on this machine")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_the_pdf_route_404s_without_a_report_or_session(session):
    from fastapi.testclient import TestClient

    from carbon_r.agent.session import _SESSIONS
    from carbon_r.main import app

    _SESSIONS[session.session_id] = session
    client = TestClient(app)
    assert client.get(f"/report/{session.session_id}.pdf").status_code == 404
    assert client.get("/report/sess_nope.pdf").status_code == 404


# --- a spend row read from a purchase ledger cites that ledger -------------------------------


logged: list[dict] = []
LEDGER_ROW = {
    "description": "flour",
    "amount": "1000.00",
    "currency": "SGD",
    "spent_on": "2025-03-03",
}


def _ledger_spend(
    toolkit, session, *, document_id="doc_test", kind="purchase_ledger", name_it=True
):
    """One confirmed spend row, with the ledger reading the session would hold."""
    session.readings[document_id] = {"document_kind": kind, "normalised": {"rows": [LEDGER_ROW]}}
    toolkit._suggest = lambda description: ok(
        {"candidates": [{"category": "naics_311211"}]}, "suggested"
    )
    toolkit._confirm = lambda description, category, offered: ok(
        {"factor": {"category": category}, "confirmed_by_user": True}, "confirmed"
    )
    toolkit._spend = lambda *a, **k: ok(
        {"activity": {"amount": "750.00", "unit": "USD"}, "fx": {}}, "converted"
    )
    logged.clear()

    def log(*args, **kwargs):
        logged.append(kwargs)
        return ok({"spend_item_id": 9}, "logged")

    toolkit._log_spend = log
    row = {
        "description": "flour",
        "amount": "1000",
        "currency": "SGD",
        "spent_on": "2025-03-03",
    }
    if name_it:
        row["document_id"] = document_id
    dispatch(toolkit, "match_spend_item", **row)
    return dispatch(toolkit, "match_spend_item", **row, confirmed_category="naics_311211")


def test_a_ledger_row_remembers_the_ledger_it_came_from(toolkit, session):
    result = _ledger_spend(toolkit, session)
    assert result.status == "ok"
    assert session.spend_documents[result.data["activity_ref"]] == "doc_test"


def test_a_spend_row_naming_a_document_that_is_not_a_ledger_is_refused(toolkit, session):
    result = _ledger_spend(toolkit, session, kind="electricity_bill")
    assert result.status == "error"
    assert "not a purchase ledger" in result.message
    assert session.spend_documents == {} and session.activities == {}


def test_a_spend_row_naming_an_unknown_document_is_refused(toolkit, session):
    assert _ledger_spend(toolkit, session, document_id="doc_nope").status == "error"


def test_a_spend_typed_in_the_chat_has_no_ledger(toolkit, session):
    toolkit._suggest = lambda description: ok({"candidates": [{"category": "c"}]}, "s")
    toolkit._confirm = lambda d, c, o: ok({"factor": {"category": c}}, "c")
    toolkit._spend = lambda *a, **k: ok({"activity": {"amount": "1", "unit": "USD"}, "fx": {}}, "x")
    toolkit._log_spend = lambda *a, **k: ok({"spend_item_id": 1}, "logged")
    row = {"description": "flour", "amount": "10", "currency": "SGD", "spent_on": "2025-03-03"}
    dispatch(toolkit, "match_spend_item", **row)
    assert dispatch(toolkit, "match_spend_item", **row, confirmed_category="c").status == "ok"
    assert session.spend_documents == {}


def test_the_report_line_for_a_ledger_row_names_the_ledger_and_page(toolkit, session):
    from test_report import DIESEL, _calc

    toolkit._save_report, _ = _fake_save()
    session.activities["act_1"] = {"document_id": "spend_item"}
    session.spend_documents["act_1"] = "doc_test"
    session.spend_item_ids["act_1"] = 9
    session.calculations["calc_1"] = _calc([DIESEL])
    item = dispatch(toolkit, "build_report").data["items"][0]
    assert (item["document_id"], item["document_name"], item["source_page"]) == (
        "doc_test",
        "elec_001.pdf",
        1,
    )
    assert item["spend_item_id"] == 9


def test_the_spend_log_is_told_which_ledger_the_row_came_from(toolkit, session):
    _ledger_spend(toolkit, session)
    assert logged[-1]["document_id"] == "doc_test"
    assert logged[-1]["document_name"] == "elec_001.pdf"


# --- the guard: the citation does not depend on the model remembering document_id ----------


def test_a_ledger_row_with_no_document_id_is_filled_in_from_the_ledger(toolkit, session):
    result = _ledger_spend(toolkit, session, name_it=False)
    assert result.status == "ok"
    assert result.data["source_document_id"] == "doc_test"
    assert "Cites ledger doc_test" in result.message
    assert session.spend_documents[result.data["activity_ref"]] == "doc_test"
    assert logged[-1]["document_id"] == "doc_test"


def test_naming_a_ledger_that_does_not_hold_the_row_is_refused(toolkit, session):
    session.readings["doc_test"] = {
        "document_kind": "purchase_ledger",
        "normalised": {"rows": [LEDGER_ROW | {"description": "rice"}]},
    }
    toolkit._suggest = lambda description: ok({"candidates": [{"category": "c"}]}, "s")
    result = dispatch(
        toolkit,
        "match_spend_item",
        description="flour",
        amount="1000",
        currency="SGD",
        spent_on="2025-03-03",
        document_id="doc_test",
    )
    assert result.status == "error"
    assert "No row matching" in result.message


def test_a_row_the_user_changed_is_not_cited_to_the_ledger(toolkit, session):
    """Same description, a different amount: not the ledger's row, so no document."""
    session.readings["doc_test"] = {
        "document_kind": "purchase_ledger",
        "normalised": {"rows": [LEDGER_ROW]},
    }
    toolkit._suggest = lambda description: ok({"candidates": [{"category": "c"}]}, "s")
    toolkit._confirm = lambda d, c, o: ok({"factor": {"category": c}}, "c")
    toolkit._spend = lambda *a, **k: ok({"activity": {"amount": "1", "unit": "USD"}, "fx": {}}, "x")
    toolkit._log_spend = lambda *a, **k: ok({"spend_item_id": 1}, "logged")
    row = {"description": "flour", "amount": "900", "currency": "SGD", "spent_on": "2025-03-03"}
    dispatch(toolkit, "match_spend_item", **row)
    result = dispatch(toolkit, "match_spend_item", **row, confirmed_category="c")
    assert result.status == "ok" and result.data["source_document_id"] is None
    assert session.spend_documents == {}


def test_a_row_in_two_ledgers_with_none_named_is_refused(toolkit, session):
    for name in ("doc_test", "doc_two"):
        session.readings[name] = {
            "document_kind": "purchase_ledger",
            "normalised": {"rows": [LEDGER_ROW]},
        }
    toolkit._suggest = lambda description: ok({"candidates": [{"category": "c"}]}, "s")
    result = dispatch(
        toolkit,
        "match_spend_item",
        description="flour",
        amount="1000",
        currency="SGD",
        spent_on="2025-03-03",
    )
    assert result.status == "error"
    assert "more than one ledger" in result.message
