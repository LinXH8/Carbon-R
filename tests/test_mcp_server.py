"""The MCP layer: the agent's tools over a second transport, with nothing added or removed.

The logic is in `McpToolkit` and is tested with the same fakes as the agent's toolkit, so no
database, key or network is needed. One test drives the real SDK server in memory, to prove
the wiring: the tool list, a call, and one session per connection.
"""

import json

import anyio

from carbon_r import mcp_server
from carbon_r.agent.session import Session
from carbon_r.agent.toolspec import ARG_MODELS, TOOL_NAMES, schema_for
from carbon_r.api.uploads import MAX_UPLOAD_BYTES
from carbon_r.mcp_server import REGISTER_DOCUMENT, McpToolkit
from conftest import pair

# --- the tool list ----------------------------------------------------------------


def test_tools_are_the_agents_tools_plus_register_document():
    names = [tool.name for tool in McpToolkit.tools()]
    assert names == [*TOOL_NAMES, REGISTER_DOCUMENT]


def test_tool_schemas_come_from_the_argument_models():
    by_name = {tool.name: tool for tool in McpToolkit.tools()}
    for name, model in ARG_MODELS.items():
        assert by_name[name].input_schema == model.model_json_schema()
    # Not the provider's strict schema, which makes every optional field required-but-null.
    assert by_name["lookup_emission_factor"].input_schema != schema_for(
        ARG_MODELS["lookup_emission_factor"]
    )


def test_a_tool_added_to_the_agent_is_listed_without_a_change_here(monkeypatch):
    from pydantic import BaseModel

    class NewArgs(BaseModel):
        thing: str

    monkeypatch.setitem(ARG_MODELS, "new_tool", NewArgs)
    monkeypatch.setitem(mcp_server.TOOL_DESCRIPTIONS, "new_tool", "A tool added later.")
    assert "new_tool" in [tool.name for tool in McpToolkit.tools()]


def test_every_tool_has_a_description():
    assert all(tool.description for tool in McpToolkit.tools())


# --- calls pass through the agent's dispatch --------------------------------------


def test_a_call_returns_the_agents_envelope_unchanged(toolkit, session):
    connection = McpToolkit(session, toolkit)
    result = connection.call("extract_from_document", {"document_id": "doc_test"})
    assert result.status == "ok"
    assert set(result.model_dump()) == {"status", "data", "message"}
    assert result.data["activities"]  # the handles the agent would have been given


def test_handles_persist_across_calls_in_one_connection(toolkit, session):
    connection = McpToolkit(session, toolkit)
    connection.call("extract_from_document", {"document_id": "doc_test"})
    connection.call(
        "lookup_emission_factor",
        {"category": "electricity_grid_sg", "unit": "kg CO2 / kWh", "year": 2025},
    )
    result = connection.call("calculate_emissions", {"pairs": [pair("act_1", "factor_1")]})
    assert result.status == "ok"
    assert result.data["lines"][0]["factor"]["publisher"]  # rule 2: the source travels with it
    assert result.data["required_disclosures"]  # the sentences, rendered by the toolkit
    assert [p["tool"] for p in session.tool_payloads][-1] == "calculate_emissions"


def test_the_model_cannot_pass_a_quantity(toolkit, session):
    connection = McpToolkit(session, toolkit)
    result = connection.call(
        "calculate_emissions", {"pairs": [pair("act_1", "factor_1")], "kg_co2e": "1"}
    )
    assert result.status == "error"  # extra="forbid": rule 1 holds on this transport too


def test_an_unknown_tool_is_an_error_not_an_exception(toolkit, session):
    result = McpToolkit(session, toolkit).call("delete_everything", {})
    assert result.status == "error"
    assert "No tool named" in result.message


def test_missing_arguments_are_an_error_result(toolkit, session):
    result = McpToolkit(session, toolkit).call("lookup_emission_factor", None)
    assert result.status == "error"


# --- register_document -------------------------------------------------------------


def _connection(tmp_path) -> McpToolkit:
    return McpToolkit(Session(session_id="sess_mcp"))


def test_register_document_makes_it_known_to_the_session(tmp_path, monkeypatch):
    monkeypatch.setattr("carbon_r.api.uploads.UPLOAD_DIR", tmp_path / "uploads")
    bill = tmp_path / "bill.pdf"
    bill.write_bytes(b"%PDF-1.4 synthetic")
    connection = _connection(tmp_path)

    result = connection.call(REGISTER_DOCUMENT, {"path": str(bill)})

    assert result.status == "ok"
    document_id = result.data["document_id"]
    assert connection.session.known_document(document_id).filename == "bill.pdf"
    # The stored copy is under a generated name, never the client's path.
    assert connection.session.documents[document_id].path.parent == tmp_path / "uploads"


def test_register_document_refuses_a_file_type_it_cannot_read(tmp_path):
    secret = tmp_path / "id_rsa"
    secret.write_text("-----BEGIN KEY-----")
    result = _connection(tmp_path).call(REGISTER_DOCUMENT, {"path": str(secret)})
    assert result.status == "error"
    assert "not a document" in result.message


def test_register_document_checks_the_suffix_before_reading(tmp_path, monkeypatch):
    target = tmp_path / "notes.txt"
    target.write_text("x")
    read = []
    monkeypatch.setattr(type(target), "read_bytes", lambda self: read.append(self) or b"")
    _connection(tmp_path).call(REGISTER_DOCUMENT, {"path": str(target)})
    assert read == []


def test_register_document_refuses_a_missing_file(tmp_path):
    result = _connection(tmp_path).call(REGISTER_DOCUMENT, {"path": str(tmp_path / "gone.pdf")})
    assert result.status == "error"
    assert "No file" in result.message


def test_register_document_refuses_an_oversize_file_without_reading_it(tmp_path, monkeypatch):
    big = tmp_path / "scan.pdf"
    big.write_bytes(b"0")
    real_stat = big.stat()

    class Sized:
        st_size = MAX_UPLOAD_BYTES + 1
        st_mode = real_stat.st_mode

    monkeypatch.setattr(type(big), "stat", lambda self, **kw: Sized())
    monkeypatch.setattr(type(big), "is_file", lambda self: True)
    result = _connection(tmp_path).call(REGISTER_DOCUMENT, {"path": str(big)})
    assert result.status == "error"
    assert "limit" in result.message


def test_register_document_refuses_an_empty_file(tmp_path, monkeypatch):
    monkeypatch.setattr("carbon_r.api.uploads.UPLOAD_DIR", tmp_path / "uploads")
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    result = _connection(tmp_path).call(REGISTER_DOCUMENT, {"path": str(empty)})
    assert result.status == "error"


def test_register_document_is_recorded_like_any_other_call(tmp_path, monkeypatch):
    monkeypatch.setattr("carbon_r.api.uploads.UPLOAD_DIR", tmp_path / "uploads")
    bill = tmp_path / "bill.png"
    bill.write_bytes(b"\x89PNG")
    connection = _connection(tmp_path)
    connection.call(REGISTER_DOCUMENT, {"path": str(bill)})
    assert connection.session.tool_payloads[-1]["tool"] == REGISTER_DOCUMENT


def test_register_document_rejects_extra_arguments(tmp_path):
    result = _connection(tmp_path).call(REGISTER_DOCUMENT, {"path": "a.pdf", "document_id": "x"})
    assert result.status == "error"


# --- the instructions state the rules ---------------------------------------------


def test_the_instructions_state_the_rules_a_client_must_keep():
    text = mcp_server.INSTRUCTIONS.lower()
    for phrase in (
        "never do arithmetic",
        "not assured",
        "indicative",
        "non-singapore",
        "no_results",
        "register_document",
    ):
        assert phrase in text


# --- the SDK wiring ----------------------------------------------------------------


def _round_trip(*calls):
    """Open one in-memory connection, make `calls`, return their results."""
    from mcp.client import Client

    async def run():
        async with Client(mcp_server.build_server()) as client:
            listed = await client.list_tools()
            results = [await client.call_tool(name, arguments) for name, arguments in calls]
            return client, listed, results

    return anyio.run(run)


def test_the_sdk_server_lists_every_tool_and_returns_the_envelope():
    _, listed, (result,) = _round_trip(("lookup_emission_factor", {"category": "x"}))
    assert [tool.name for tool in listed.tools] == [*TOOL_NAMES, REGISTER_DOCUMENT]
    # Invalid arguments: an error result with the envelope, not a transport failure.
    assert result.is_error is True
    body = json.loads(result.content[0].text)
    assert body["status"] == "error"
    assert result.structured_content == body


def test_the_sdk_server_carries_the_instructions():
    from mcp.client import Client

    async def run():
        async with Client(mcp_server.build_server()) as client:
            return client.instructions

    assert anyio.run(run) == mcp_server.INSTRUCTIONS
