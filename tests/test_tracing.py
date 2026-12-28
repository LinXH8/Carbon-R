"""Tracing is optional: off it must change nothing, on it must not send content by default."""

import pytest

from carbon_r import tracing
from carbon_r.agent.loop import AgentRun, run_agent
from carbon_r.config import get_settings
from carbon_r.tools.base import ok
from conftest import call, fake_client


@pytest.fixture(autouse=True)
def _fresh_tracing():
    tracing.reset()
    yield
    tracing.reset()


@pytest.fixture
def configured(monkeypatch):
    settings = get_settings()
    for name, value in (
        ("langfuse_public_key", "pk-test"),
        ("langfuse_secret_key", "sk-test"),
        ("langfuse_host", "https://langfuse.invalid"),
    ):
        monkeypatch.setattr(settings, name, value)
    return settings


class FakeSpan:
    def __init__(self, record: dict) -> None:
        self.record = record

    def update(self, **fields) -> None:
        self.record["updates"].append(fields)

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        self.record["closed"] = True
        return False


class FakeLangfuse:
    def __init__(self) -> None:
        self.spans: list[dict] = []

    def start_as_current_observation(self, **fields):
        record = {**fields, "updates": [], "closed": False}
        self.spans.append(record)
        return FakeSpan(record)


# --- off ----------------------------------------------------------------------------


def test_with_no_keys_there_is_no_client():
    assert tracing.client() is None


def test_with_no_keys_the_wrappers_call_straight_through(toolkit):
    result = tracing.traced_dispatch(
        toolkit, "extract_from_document", '{"document_id": "doc_test"}'
    )
    assert result.status == "ok"
    assert [p["tool"] for p in toolkit.session.tool_payloads] == ["extract_from_document"]


def test_a_partly_configured_environment_is_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "langfuse_public_key", "pk-test")
    assert tracing.client() is None


def test_a_missing_extra_turns_tracing_off_without_failing(configured, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def refuse_langfuse(name, *args, **kwargs):
        if name.split(".")[0] == "langfuse":
            raise ImportError("No module named 'langfuse'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse_langfuse)
    assert tracing.client() is None
    assert tracing.client() is None  # a failed start is not retried on every request


def test_the_agent_loop_is_unchanged_with_tracing_off(session):
    client = fake_client([])
    run = run_agent(session, "hello", client=client)
    assert isinstance(run, AgentRun)


# --- content is withheld ------------------------------------------------------------


def test_content_is_masked_by_default():
    assert tracing._mask("the customer's bill") == tracing.OMITTED
    assert tracing._mask({"a": 1}) == tracing.OMITTED


def test_content_is_kept_only_when_capture_is_switched_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "langfuse_capture_content", True)
    assert tracing._mask("the customer's bill") == "the customer's bill"


# --- on -----------------------------------------------------------------------------


def test_a_tool_call_is_a_span_with_its_status(toolkit, monkeypatch):
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    result = tracing.traced_dispatch(
        toolkit, "extract_from_document", '{"document_id": "doc_test"}'
    )
    assert result.status == "ok"
    (span,) = lf.spans
    assert span["name"] == "extract_from_document"
    assert span["as_type"] == "tool"
    assert span["updates"][0]["metadata"] == {"status": "ok"}
    assert span["closed"]


def test_a_failed_tool_call_is_marked_as_an_error_level(toolkit, monkeypatch):
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    tracing.traced_dispatch(toolkit, "no_such_tool", "{}")
    assert lf.spans[0]["updates"][0]["level"] == "ERROR"


def test_a_tracing_failure_never_becomes_a_tool_failure(toolkit, monkeypatch):
    class Broken(FakeSpan):
        def update(self, **fields):
            raise RuntimeError("langfuse is down")

    class BrokenLangfuse(FakeLangfuse):
        def start_as_current_observation(self, **fields):
            return Broken({"updates": [], "closed": False})

    monkeypatch.setattr(tracing, "client", lambda: BrokenLangfuse())
    result = tracing.traced_dispatch(
        toolkit, "extract_from_document", '{"document_id": "doc_test"}'
    )
    assert result.status == "ok"


def test_a_run_is_one_agent_span_carrying_the_run_id(session, monkeypatch):
    pytest.importorskip("langfuse")  # propagate_attributes comes from the extra
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    run = run_agent(session, "hello", client=fake_client([]))
    agent = lf.spans[0]
    assert agent["name"] == "run-agent"
    assert agent["as_type"] == "agent"
    assert agent["updates"][-1]["metadata"]["run_id"] == run.run_id
    assert agent["updates"][-1]["metadata"]["stopped_reason"] == "completed"
    assert agent["closed"]


def test_the_loops_tool_calls_become_spans_inside_the_run(session, toolkit, monkeypatch):
    pytest.importorskip("langfuse")
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    client = fake_client(
        call("extract_from_document", document_id="doc_test"),
        [],
    )
    run_agent(session, "read it", client=client, toolkit=toolkit)
    assert [s["name"] for s in lf.spans] == ["run-agent", "extract_from_document"]


def test_the_result_type_is_unchanged_by_the_wrapper():
    assert ok({}, "m").status == "ok"
    assert run_agent.__name__ == "run_agent"  # functools.wraps keeps the name for logs and docs


def test_a_lookup_is_a_retriever_and_a_calculation_stays_a_tool(toolkit, monkeypatch):
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    for name in ("lookup_emission_factor", "search_methodology", "calculate_emissions"):
        tracing.traced_dispatch(toolkit, name, "{}")
    assert [s["as_type"] for s in lf.spans] == ["retriever", "retriever", "tool"]


def test_every_retriever_is_a_real_tool():
    from carbon_r.agent.toolspec import ARG_MODELS

    assert set(ARG_MODELS) >= tracing.RETRIEVERS


def test_span_names_are_the_tool_names_with_no_per_call_value(toolkit, monkeypatch):
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    tracing.traced_dispatch(toolkit, "extract_from_document", '{"document_id": "doc_1"}')
    tracing.traced_dispatch(toolkit, "extract_from_document", '{"document_id": "doc_2"}')
    assert {s["name"] for s in lf.spans} == {"extract_from_document"}


def test_the_client_is_told_its_environment_and_release(configured, monkeypatch):
    seen = {}

    class Recorder:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    langfuse = pytest.importorskip("langfuse")
    monkeypatch.setattr(langfuse, "Langfuse", Recorder)
    monkeypatch.setattr(get_settings(), "langfuse_environment", "production")
    assert tracing.client() is not None
    from carbon_r import __version__

    assert seen["environment"] == "production"
    assert seen["release"] == __version__


def test_session_scope_is_a_no_op_when_tracing_is_off():
    with tracing.session_scope("sess_1"):
        pass


def test_mcp_tool_calls_are_traced_when_tracing_is_on(monkeypatch):
    from carbon_r.mcp_server import McpToolkit

    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "client", lambda: lf)
    monkeypatch.setattr(
        tracing, "session_scope", lambda _id: __import__("contextlib").nullcontext()
    )
    result = McpToolkit().call("no_such_tool", {})
    assert result.status == "error"
    assert [s["name"] for s in lf.spans] == ["no_such_tool"]


def test_the_app_flushes_tracing_when_it_stops(monkeypatch):
    from fastapi.testclient import TestClient

    from carbon_r.main import app

    flushed = []
    monkeypatch.setattr(tracing, "flush", lambda: flushed.append(True))
    with TestClient(app):
        assert flushed == []
    assert flushed == [True]


@pytest.mark.parametrize("name", ["LANGFUSE_HOST", "LANGFUSE_BASE_URL"])
def test_the_host_can_be_given_under_either_of_langfuses_names(monkeypatch, name):
    from carbon_r.config import Settings

    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    monkeypatch.delenv("LANGFUSE_BASE_URL", raising=False)
    monkeypatch.setenv(name, "https://langfuse.invalid")
    assert Settings(_env_file=None).langfuse_host == "https://langfuse.invalid"


def test_a_model_call_is_named_only_when_tracing_is_on(monkeypatch):
    monkeypatch.setattr(tracing, "client", lambda: None)
    assert tracing.generation_name("decide-next-step") == {}
    monkeypatch.setattr(tracing, "client", lambda: object())
    assert tracing.generation_name("decide-next-step") == {"name": "decide-next-step"}
