"""An MCP server over the same tools the agent loop uses.

`McpToolkit` is the part with the logic and has no MCP SDK in it, so it is tested without a
transport. `build_server` and `main` are the thin wiring to the SDK; `python -m
carbon_r.mcp_server` serves one client over stdio, which is how Claude Desktop starts a
server.

Three things this layer decides, and why:

1. **The tool list is read from `agent.toolspec`, never written out here.** A tool added to
   `ARG_MODELS` appears over MCP with its description and schema, with no change in this
   file. The only tool defined here is `register_document`.
2. **Every call goes through `Toolkit.dispatch`.** Argument validation, the never-raises
   behaviour, the handle workspace and the `{status, data, message}` envelope are the
   agent's, byte for byte. This module adds nothing to a result and removes nothing from one.
3. **One session per connection.** The `act_N`, `factor_N` and `calc_N` handles that the
   tools hand out live in a `Session`, so a connection gets its own, created when it opens.

What an MCP client does NOT get is the agent loop: `agent.audit` (a number in the reply that
no tool produced, a quote that no tool returned) and the caveats the loop appends run on the
loop's reply, and here the reply is the client's own. `INSTRUCTIONS` states the rules to the
client's model, but a statement is not a check. Rule 1 holds for every figure the SERVER
returns; it cannot be enforced on what a client's model then writes. See
docs/blocks/TIER3_BLOCK4.md.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from carbon_r import tracing
from carbon_r.agent.session import Session, create_session
from carbon_r.agent.tools import Toolkit
from carbon_r.agent.toolspec import ARG_MODELS, TOOL_DESCRIPTIONS
from carbon_r.api.uploads import ALLOWED_SUFFIXES, MAX_UPLOAD_BYTES, UploadRejected, save_upload
from carbon_r.tools.base import ToolResult, error, ok

log = logging.getLogger("carbon_r.mcp")

REGISTER_DOCUMENT = "register_document"

INSTRUCTIONS = """\
Carbon R turns documents into greenhouse-gas figures that can be audited line by line, and
answers methodology and peer-disclosure questions from cited sources.

Rules for whoever writes the answer. Nothing here checks your reply, so they are yours to keep.

- Never do arithmetic. Every multiplication, sum, pro-rating and unit conversion is done by
  the tools. State only numbers a tool returned; if you need a figure, call the tool for it.
  Totals come from calculate_emissions, not from adding its lines yourself.
- Quote a figure together with its source: the factor, unit, publisher, year, document and
  page the result lists.
- State the method (location-based, activity-based), flag estimated readings, and pass on
  every sentence in a result's `required_disclosures`.
- Label non-Singapore factors as such. A spend-based Scope 3 figure is indicative with high
  uncertainty. Estimates are not assured.
- Peer figures are self-reported under each company's own boundary and period; say so, and
  do not compare them like-for-like.
- A status of no_results is an answer: say that nothing was found and ask. Never guess a
  factor, interpolate one, or substitute a neighbouring year without saying so.
- To read a document, first call register_document with its local path, then pass the
  document_id it returns to extract_from_document.
"""


class RegisterDocumentArgs(BaseModel):
    """Arguments of the one tool this server defines itself."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(
        description="Path on this machine to a PDF, PNG or JPEG: an electricity bill, an LPG "
        "invoice, a fuel-card statement or a purchase ledger."
    )


REGISTER_DOCUMENT_DESCRIPTION = (
    "Make a local file available to extract_from_document. Returns the document_id to pass to "
    "it. Accepts PDF, PNG and JPEG up to 10 MB. It reads nothing from the file and returns no "
    "figure."
)


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str
    input_schema: dict


class McpToolkit:
    """The agent's tools, bound to one session, in the shape an MCP server needs."""

    def __init__(self, session: Session | None = None, toolkit: Toolkit | None = None) -> None:
        self.session = session or create_session()
        self.toolkit = toolkit or Toolkit(self.session)

    @staticmethod
    def tools() -> list[McpTool]:
        """Every agent tool, then `register_document`. Order follows `ARG_MODELS`."""
        listed = [
            McpTool(name, TOOL_DESCRIPTIONS[name], model.model_json_schema())
            for name, model in ARG_MODELS.items()
        ]
        listed.append(
            McpTool(
                REGISTER_DOCUMENT,
                REGISTER_DOCUMENT_DESCRIPTION,
                RegisterDocumentArgs.model_json_schema(),
            )
        )
        return listed

    def call(self, name: str, arguments: dict | None) -> ToolResult:
        """Run one tool. Never raises; the result is recorded in the session like any other."""
        arguments = arguments or {}
        if name == REGISTER_DOCUMENT:
            result = self._register_document(arguments)
            self.session.record(name, result)
            return result
        with tracing.session_scope(self.session.session_id):
            return tracing.traced_dispatch(self.toolkit, name, json.dumps(arguments))

    def _register_document(self, arguments: dict) -> ToolResult:
        try:
            args = RegisterDocumentArgs.model_validate(arguments)
        except ValueError as exc:
            return error(f"Arguments for {REGISTER_DOCUMENT} are not valid ({exc}).")

        path = Path(args.path).expanduser()
        # The suffix and the size are checked BEFORE a byte is read, so naming some other file
        # (a key, a dotfile) reads nothing; save_upload then applies the same rules as /upload.
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            allowed = ", ".join(sorted(ALLOWED_SUFFIXES))
            return error(
                f"{path.name!r} is not a document this server can read. Allowed: {allowed}."
            )
        if not path.is_file():
            return error(f"No file at {str(path)!r}.")
        size = path.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            return error(
                f"That file is {size / 1_048_576:.1f} MB; the limit is "
                f"{MAX_UPLOAD_BYTES // 1_048_576} MB."
            )

        try:
            document = save_upload(self.session, filename=path.name, data=path.read_bytes())
        except UploadRejected as exc:
            return error(str(exc))
        except OSError as exc:
            return error(f"Could not read {str(path)!r}: {exc.strerror or exc}.")

        return ok(
            {
                "document_id": document.document_id,
                "filename": document.filename,
                "content_type": document.content_type,
                "size_bytes": document.size_bytes,
            },
            f"Registered {document.filename} as {document.document_id}. "
            "Pass the document_id to extract_from_document.",
        )


def build_server():
    """The SDK server: tools listed from `McpToolkit.tools()`, one session per connection."""
    from mcp import types
    from mcp.server.lowlevel import Server

    @asynccontextmanager
    async def lifespan(_server) -> AsyncIterator[McpToolkit]:
        connection = McpToolkit()
        log.info("connection opened session=%s", connection.session.session_id)
        yield connection

    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t.name, description=t.description, input_schema=t.input_schema)
                for t in McpToolkit.tools()
            ]
        )

    async def call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        connection: McpToolkit = ctx.lifespan_context
        result = connection.call(params.name, params.arguments)
        log.info("tool=%s status=%s", params.name, result.status)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=result.model_dump_json())],
            structured_content=result.model_dump(mode="json"),
            # `no_results` is an answer, not a failure; only `error` is flagged as one.
            is_error=result.status == "error",
        )

    return Server(
        "carbon-r",
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def serve_stdio() -> None:
    from mcp.server.stdio import stdio_server

    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    import anyio

    # stdout is the protocol channel: a log line there would corrupt it, so log to stderr.
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        anyio.run(serve_stdio)
    finally:
        tracing.flush()  # the process is about to exit; send what is buffered


if __name__ == "__main__":
    main()
