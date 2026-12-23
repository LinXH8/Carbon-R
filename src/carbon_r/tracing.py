"""Optional Langfuse tracing, for the cost and latency numbers in the README.

Off unless `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` are all set AND
the `tracing` extra is installed (`uv sync --extra tracing`). When off, `traced_run` and
`traced_dispatch` call straight through, so the app, the tests and CI behave exactly as they
did before this module existed.

When on, one agent run is one trace, and its metadata carries the `run_id` the loop logs:

    agent_run                     the run, with its turns and stop reason
      generation (each provider call, by the OpenAI instrumentation: model, tokens, latency)
      tool:<name>                 each tool call, with its status and latency

**What is NOT sent by default is the content.** A trace is a copy of the run held by a third
party, and a run handles a customer's bill: the extracted readings, the model's questions and
answers. Unless `LANGFUSE_CAPTURE_CONTENT=true`, every input and output is replaced with a
placeholder before it leaves the process (`_mask`). Names, statuses, token counts and timings
are still recorded, and those are what a cost or latency figure needs.

Dollar cost is not computed here. Langfuse prices a generation from a model-price table, and a
price is a number with numeric significance (CLAUDE.md rule 5): read it from the provider's
own page before it is entered, or report tokens and say that cost was not priced.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable
from typing import Any

from carbon_r.config import get_settings
from carbon_r.tools.base import ToolResult

log = logging.getLogger("carbon_r.tracing")

OMITTED = "[content not captured]"

# One client for the process; `_tried` stops a failed start being retried on every request.
_client: Any = None
_tried = False


def _mask(data: Any, **_: Any) -> Any:
    """Langfuse's `mask` hook: drop every input and output unless content capture is on."""
    return data if get_settings().langfuse_capture_content else OMITTED


def reset() -> None:
    """Forget the client. For tests."""
    global _client, _tried
    _client, _tried = None, False


def client() -> Any:
    """The Langfuse client, or None when tracing is off or cannot start."""
    global _client, _tried
    if _tried:
        return _client
    settings = get_settings()
    if not settings.langfuse_configured:
        return None  # not remembered: configuration may arrive later in a test or a reload
    _tried = True
    try:
        # Importing langfuse.openai patches the OpenAI SDK, so every call in the process
        # (the loop, extraction, the judge, the embedder) becomes a generation with its token
        # counts, nested under whatever span is current.
        import langfuse.openai  # noqa: F401
        from langfuse import Langfuse

        _client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
            mask=_mask,
        )
    except ImportError:
        log.warning("LANGFUSE_* is set but the tracing extra is not installed; tracing is off.")
    except Exception:  # a tracing failure must never become an agent failure
        log.exception("Langfuse could not start; tracing is off.")
    return _client


def traced_run(run: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap `run_agent` so one call is one trace. A no-op when tracing is off."""

    @functools.wraps(run)
    def wrapper(session, message, *args, **kwargs):
        lf = client()
        if lf is None:
            return run(session, message, *args, **kwargs)
        from langfuse import propagate_attributes

        with (
            propagate_attributes(session_id=session.session_id),
            lf.start_as_current_observation(
                name="agent_run", as_type="agent", input=message
            ) as span,
        ):
            result = run(session, message, *args, **kwargs)
            try:
                span.update(
                    output=result.reply,
                    metadata={
                        "run_id": result.run_id,
                        "turns_used": result.turns_used,
                        "stopped_reason": result.stopped_reason,
                        "tools_called": len(result.tool_calls),
                    },
                )
            except Exception:
                log.exception("run_id=%s could not annotate the trace", result.run_id)
            return result

    return wrapper


def traced_dispatch(toolkit, name: str, arguments: str) -> ToolResult:
    """`toolkit.dispatch`, inside a span named for the tool. A no-op when tracing is off."""
    lf = client()
    if lf is None:
        return toolkit.dispatch(name, arguments)
    with lf.start_as_current_observation(
        name=f"tool:{name}", as_type="tool", input=arguments
    ) as span:
        result = toolkit.dispatch(name, arguments)
        try:
            span.update(
                output=result.message,
                metadata={"status": result.status},
                level="ERROR" if result.status == "error" else "DEFAULT",
            )
        except Exception:
            log.exception("could not annotate the span for %s", name)
        return result


def flush() -> None:
    """Send what is buffered. Call before the process exits (a script, the server's shutdown)."""
    if _client is not None:
        _client.flush()
