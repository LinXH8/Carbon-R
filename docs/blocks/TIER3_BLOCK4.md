# Tier 3 Block 4 — MCP server, deployment, rate limits, tracing

Written for someone who was not there. It records what was built, why it is shaped as it is, and
what has and has not been checked.

**Status (28 Dec 2026): built and tested offline; tried once by hand in Claude Desktop (below);
not deployed, no cost or latency measured.** It was built before Tier 3 Block 3
(reports, questionnaire, carbon-tax insight), which another branch is building, so that the
two can be merged afterwards. Nothing in this record is a measured claim about the live app,
because there is no live app yet.

## What this block has to do

1. Expose the agent's tools over MCP, so a client such as Claude Desktop can use them.
2. Make the app deployable, with rate limiting on every route that costs a model call.
3. Produce cost and latency numbers for the README, from traces.
4. Tag `v0.3-tier3`.

Items 3 and 4 are **open**, and deliberately last: both should be done after Block 3 is merged,
because the questionnaire and report calls are likely the expensive ones, and a tag before
them would claim a drafted questionnaire the code cannot yet produce.

## Architecture

```
MCP client (stdio) ── McpToolkit ──► Toolkit.dispatch ──► the tools      (mcp_server.py)
browser / script ──► RateLimitMiddleware ──► FastAPI ──► run_agent       (ratelimit.py, main.py)
                                                          ├─ traced_run / traced_dispatch  (tracing.py)
                                                          └─ Toolkit.dispatch ──► the tools
```

The two entrances share one `Toolkit`, so validation, the workspace of handles and the
`{status, data, message}` envelope are the same on both.

## Files added

| File | What it is |
|---|---|
| `src/carbon_r/mcp_server.py` | `McpToolkit` (no SDK in it) and the thin SDK wiring; `python -m carbon_r.mcp_server` |
| `src/carbon_r/ratelimit.py` | the limiter and a pure-ASGI middleware |
| `src/carbon_r/tracing.py` | optional Langfuse tracing: `traced_run`, `traced_dispatch` |
| `render.yaml` | Render Blueprint |
| `tests/test_mcp_server.py`, `test_ratelimit.py`, `test_tracing.py` | 20, 22 and 13 tests |

Small edits to shared files: `main.py` (the middleware), `config.py` (limits and Langfuse
settings), `agent/loop.py` (three lines: an import, `@traced_run`, and `traced_dispatch` where
`toolkit.dispatch` was), `tests/conftest.py` (an autouse fixture that switches the limiter off
for the suite), `pyproject.toml` / `uv.lock` (`mcp`, and `langfuse` as the optional `tracing`
extra), `Makefile` (`make mcp`), `.env.example`, `README.md`.

## Decisions

### The tool list is read from the agent's registry

`McpToolkit.tools()` builds the list from `ARG_MODELS` and `TOOL_DESCRIPTIONS`
(`agent/toolspec.py`). A tool added there, such as one of Block 3's, appears over MCP with no
change to this file. The one tool defined here is `register_document`. A test adds a tool to
the registry and checks that it is listed.

The schemas are `model_json_schema()`, not the strict schema the Responses API gets: strict mode
rewrites every optional field as required-but-null, which is right for a model that must fill
every field and wrong for a client that may leave one out. A test pins that the two differ.

### Every call goes through `Toolkit.dispatch`

Nothing is added to a result or removed from one. `calculate_emissions` already carries
`required_disclosures` (the rendered sentences) and the full provenance of every line, so
a client gets rule 2 and the disclosures without this layer touching them. `no_results` is
returned as a normal result; only `error` sets the MCP `is_error` flag.

### One session per connection; documents by path

The handles (`act_N`, `factor_N`, `calc_N`) live in a `Session`, so each connection gets its
own, created when it opens. `extract_from_document` needs a `document_id` that is in the
session, and over HTTP that comes from `/upload`. `register_document(path)` is the MCP
equivalent. It checks the suffix and the size BEFORE reading a byte, so naming a key file reads
nothing, and then goes through `save_upload`, the same function `/upload` uses, so the allowlist
and the size cap cannot drift apart.

### What a client does not get, said plainly

The loop's checks run on the loop's reply: `audit_figures`, `audit_quotes`, and the caveats it
appends. Over MCP the reply is the client's. The server's `instructions` state the rules
(no arithmetic, state the method, label non-Singapore factors, spend-based is indicative,
estimates are not assured, `no_results` is an answer), and every figure the server returns was
computed in Python. **That is all it can promise.** A client's model can still add two numbers
itself, and nothing here would notice. This is a known limit, recorded here and in the README,
not a defect that a later change would remove: enforcing it would need the answer to pass back
through this server.

### Rate limiting: in process, two limits, counted from the right

- A sliding window per client on `POST /chat`, `/chat/stream` and `/upload`, and a rolling daily
  cap on model calls for the whole app (`/chat` and `/chat/stream`; an upload is not a model
  call). 0 turns either off.
- **In process, because the app is already a single instance.** Sessions are in memory
  (`TIER1_BLOCK4.md`), so a second worker would split a conversation before it split a limit.
  If sessions ever move to a table, the limiter has to move with them.
- A refused request is not counted, so being limited does not lengthen the wait; and a request
  refused by the per-client window does not spend the daily cap (both are tested).
- **Client identity is counted from the right of `X-Forwarded-For`.** The client may write the
  start of that header; only the entries the app's own proxy appended can be believed. With one
  trusted hop the key is the last entry. A test shows that changing the part the client controls
  does not buy a fresh window. `TRUSTED_PROXY_HOPS=0` ignores the header.
- `/health` and the pages are exempt: a platform's health check must never get a 429.
- The table of clients is pruned once it passes 1,000 entries, so rotating addresses cannot grow
  it without bound.
- The defaults (10 a minute, 500 a day) are a guard, **not a measured capacity**.

### Tracing sends no content unless asked

A trace is a copy of the run held by a third party, and a run handles a customer's bill.
Langfuse's `mask` hook replaces every input and output with a placeholder unless
`LANGFUSE_CAPTURE_CONTENT=true`. Names, statuses, token counts and timings are kept, and those
are what a cost or latency figure needs. With no keys, or without the extra installed, the
wrappers call straight through; a tracing failure is logged and never becomes an agent failure
(tested).

Dollar cost is **not** computed. Langfuse prices a generation from a model-price table, and a
price is a number with numeric significance (rule 5): it has to be read from the provider's own
page before it is entered. Until then the README can report tokens and latency, and must say
cost was not priced.

### Deployment on Render, as a Blueprint

One Docker web service from the existing `Dockerfile`, one instance, the free plan (changed from a
paid plan on 28 Dec 2026 to cost nothing: a free service sleeps when idle and loses every
session, which a demo can accept), `/health` as the check, secrets `sync: false`. No
persistent disk: the image runs as a non-root user and a mounted disk's ownership is a known
trap, uploads belong to sessions that do not survive a restart anyway, and so the cost of
skipping it is nothing the app promises. The database stays the Supabase project the migrations
already target.

## Evidence

All from this branch, 21 Dec 2026, on a laptop with no database and no keys:

- Full offline suite, two ways. With the `tracing` extra installed: **1315 passed, 34 skipped**.
  Without it (`uv sync --locked`, which is what CI installs): **1313 passed, 36 skipped**; the
  two extra skips are the tracing tests that `importorskip("langfuse")`. 20 + 22 + 13 = 55 of
  the tests are this block's. The other skips are the database- and key-dependent tests;
  `main`'s own count was not run for comparison. `ruff check` and `ruff format --check` clean.
- Real stdio, not the in-memory test: a client started `python -m carbon_r.mcp_server`
  as a subprocess, listed **9 tools** (the agent's 8 plus `register_document`), received the
  instructions (1,349 characters), and got an `error` envelope for a missing file and for a
  factor lookup with no database. The log lines went to stderr, so the protocol channel on
  stdout was clean.

## Defects found, and what caught them

- **The limiter broke 22 existing API tests.** They all use the process-wide `main.app`, and at
  10 requests a minute they started getting 429. Caught by the first full-suite run after the
  middleware was installed, not by the new tests. Fixed with an autouse fixture in `conftest.py`
  that switches the app's limiter off, and `test_ratelimit.py` turns it on where it is under test.
- **A wrong test, not a wrong tool.** The first MCP test looked a 2024 factor up for a 2025
  activity, and `calculate_emissions` refused it ("belongs to 2025, but the factor was looked up
  for 2024"). The refusal is the behaviour rule 7 wants; the test was fixed, not the tool.
- **The first plan said to key the limiter on the first `X-Forwarded-For` entry.** That is the
  entry the client writes, so anyone could mint a fresh window per request. Changed to count from
  the right before any code was written.

## What is open, and what is a known limit

**Open (needs the live app or Block 3):**

1. **Deployed on Render's free plan (28 Dec 2026); see "Rate limit behind Render" below.** `PORT=8000`
   routes correctly (health, `/` and `/app` answer). The `TRUSTED_PROXY_HOPS=1` assumption was
   **wrong**.
2. ~~Hosted data not loaded.~~ **Already loaded (checked 28 Dec 2026).** The five loaders were
   run against the database `DATABASE_URL` names and changed nothing (1,016 EPA rows, 19,723
   index terms, 768 methodology chunks, 2,884 peer chunks, 0 embedding tokens). The hosted app
   answered a methodology question with verbatim quotes and a spend question with five
   candidate categories.
3. ~~Not tried in Claude Desktop.~~ **Tried once by hand, 28 Dec 2026** (see "Claude Desktop, one
   manual session" below).
4. ~~Langfuse never connected to a real project.~~ **Connected and read back, 28 Dec 2026** (see
   "Tracing audit" below), on the `development` environment. **The hosted app too, 28 Dec 2026:**
   one `/chat` request to the Render URL gave a `run-agent` trace in the `production`
   environment (two `decide-next-step` generations and a `lookup_emission_factor` retriever).
5. **No cost or latency numbers**, and dollar cost needs a verified price first (above).
6. **No tag.** `v0.3-tier3` waits for Block 3.
7. **The leak check failed on the new `uv.lock` lines, and is cleared (23 Dec 2026).** Five short
   numbers (listed in the five `uv.lock` entries of `data/leak_check_coincidences.json`, not
   repeated here) occur as digit runs inside package hashes, download URLs and
   byte sizes in the lock entries for `mcp`, `langfuse` and their dependencies, and each equals a
   verified peer figure by coincidence. Each context was read before the entry was made; five
   reviewed entries for `uv.lock` are in `data/leak_check_coincidences.json`, and the check now
   exits 0. A branch that regenerates `uv.lock` after the merge may need the same again.

**Known limits:**

- The MCP transport does not run the answer audit (above).
- Rate-limit state and sessions are lost on restart, and a second instance would break both.
- An MCP call is its own trace (no run around it), grouped with its connection's other calls by
  session id. Content is masked there too.

## Rate limit behind Render (28 Dec 2026)

The first deploy assumed Render appends the client as the last `X-Forwarded-For` entry
(`TRUSTED_PROXY_HOPS=1`). A burst of 14 uploads, each with a different spoofed address, never
got a 429; 14 with no header got one only at the 13th; 14 with one repeated spoofed address
alternated 415, 429, 415, 429. With 2 hops nothing was limited at all.

`RATE_LIMIT_DEBUG=true` (masked addresses in the log) showed why. A plain request arrives with
three entries, a spoofed one with four, the spoof first:

```
[ spoofed ]  client | cloudflare edge | render load balancer
```

The free service is behind Cloudflare as well as Render's own balancer, and both vary from
request to request (several `172.68.x` and `10.x` addresses), so keying on the last or the
second-last entry splits one visitor over several windows and shares a window between visitors.
The visitor is third from the right: `TRUSTED_PROXY_HOPS=3`, and the spoofed entry sits fourth,
out of reach. **Verified on the live app with `TRUSTED_PROXY_HOPS=3`** (14 invalid uploads per run, limit 10 a
minute, all from one machine): a different spoofed address each time, one repeated spoofed
address, and no header at all each gave 10 accepted then 4 rejected with 429. The earlier runs
that failed had the service set to 4 by mistake: with 4 the key was the spoofed entry for
spoofed requests and a rotating balancer address for plain ones, which the debug log showed.
The value is specific to this platform's chain: a change of plan or of Render's
network could change it, so it is re-checked with the debug flag after any such change.

## Claude Desktop, one manual session (28 Dec 2026)

One person, one session, five prompts, over stdio with the config in the README. **This says what
happened once, not how often.** It is not an accuracy measurement, and nothing audits the client
model's reply over this transport, so each figure was compared with the tool result by eye.

- The server connected and `tools/list` returned the agent's tools plus `register_document`.
- Grid factor for 2024: 0.402 kg CO2/kWh, EMA SES 2025 Table 2.4, no year substituted.
- Diesel for 2020: `no_results`; the client said so and did not use the 2025 figure.
- Methodology search: a quotation with document and page.
- `register_document`, `extract_from_document`, `lookup_emission_factor`,
  `calculate_emissions` on one synthetic LPG invoice: 6 x 50 kg = 0.3 t x 2939.36095 =
  881.808 kg CO2e, with the UK-factor and not-assured disclosures.
- `build_report` and `draft_questionnaire`: a saved report whose total matched the calculation,
  3 of 8 answers drafted, 5 marked as needing input. The saved test report was deleted afterwards.

**Two things it showed.**

1. **The client could not discover valid factor names.** `lookup_emission_factor` described one
   example category and unit, so for diesel and LPG the client's model read the factor table
   through a separate database connector it happened to have. The answers were right, but only
   because of that connector. The tool description now lists every loaded category and unit
   pair, and a test compares the list with the loaders' own constants. Re-tried after the
   change: the client went straight to the tool.
2. **A first call can arrive with empty arguments.** Claude Desktop loads a tool's schema on
   demand, and one call was made before that; the server returned `error` naming the three
   missing fields, and the client loaded the schema and called again. The server handled it
   correctly; this is the client's behaviour.

## Tracing audit (28 Dec 2026)

Checked `tracing.py` against the Langfuse skill's baseline and the best-practices page read that
day. Offline only: no keys, so no trace was sent and none was read back.

Changed: the host may be given as `LANGFUSE_HOST` or Langfuse's current `LANGFUSE_BASE_URL`;
the agent loop's model call is named `decide-next-step` (the default was `OpenAI-generation` for
every call); names are verb-first and carry no per-run value (`run-agent`, and the tool's own name
in place of `tool:<name>`); lookups and searches are typed `retriever`, the rest `tool`;
`environment` (`LANGFUSE_ENVIRONMENT`) and `release` (the package version) are set on the
client; tracing is flushed when the server stops and when the MCP process exits; MCP tool calls
are traced. **The Dockerfile did not install the `tracing` extra, so a deployed image could
never have traced; it does now.**

Kept on purpose: inputs and outputs are masked by default (rule: a trace is a third-party copy
of a customer's bill), which departs from the page's advice to give the root observation a
readable input and output. Switch `LANGFUSE_CAPTURE_CONTENT` on only where the data is
synthetic. Not done: `user_id` (the app has no accounts), prompt linking (prompts are not in
Langfuse), thinking capture (the model's reasoning is not requested).

**Read back from Langfuse** (one request through the app's own route, run twice, `development`
environment, read with `@langfuse/cli api observations list`; the older traces endpoint now
answers 410). One trace of 7 observations, session set, release set, nested as intended:

```
AGENT      run-agent
  GENERATION decide-next-step         model + input/output/total tokens
  RETRIEVER  lookup_emission_factor
  RETRIEVER  search_methodology
    EMBEDDING  OpenAI-embedding       model + tokens
    GENERATION OpenAI-generation      the relevance judge, model + tokens
  GENERATION decide-next-step
```

Every input and output read `[content not captured]`: the mask works against the real client.
The app's shutdown flush delivered the spans.

**Found by doing it.** With real keys in `.env`, the test suite opened a live client (two tests
failed, and any test that ran the agent could have sent a trace to the project). `conftest.py`
now blanks the Langfuse settings for every test.

**Langfuse prices generations itself** (`costDetails`) from its own model-price table. That
table is unverified here, so those dollar figures are not quoted anywhere: rule 5 still applies
to a price.

Every other model call is now named too (`extract-fields`, `judge-answerability`,
`match-category`, `rank-categories`, and `embed` for the embedder), and the limiter logs one
warning when `X-Forwarded-For` has fewer entries than `TRUSTED_PROXY_HOPS`.

Read back from the `production` environment after the redeploy (28 Dec 2026): one `/chat`
methodology question gave `run-agent` > `decide-next-step`, the `search_methodology` retriever
(with `embed` and `judge-answerability` inside it), then a second `decide-next-step`. The
generations carry token counts (for example the judge: 2,476 in, 110 out); content reads
`[content not captured]`, as intended with `LANGFUSE_CAPTURE_CONTENT` unset on Render. A trace
from before the redeploy still shows `OpenAI-generation`, which is the old naming.

## After the merge with Block 3

Expect conflicts only in `pyproject.toml`, `uv.lock` (regenerate with `uv lock`), `config.py`,
`README.md` and `tests/conftest.py`. Then: confirm Block 3's tools are in the MCP list (the
registry test covers a tool added to `ARG_MODELS`, but not Block 3's wiring, so run
`McpToolkit.tools()` once and read it), re-run the offline suite, deploy, measure cost and
latency over the agent cases that include the questionnaire, and tag.

## Cost and latency, measured (29 Dec 2026)

Method: a throwaway script (not committed) patched the OpenAI SDK to record each call's reported
usage and wall time, then ran the `flow_report.py` session (elec_001, lpg_001, fuel_001 of
`makan_mates_2025`, report plus questionnaire) three times with tracing off. The README table has
the counts. Prices are the ones in SOURCES row 21; Langfuse's own price table was not used.

Findings: 12 calls per session (6 agent turns, plus a classification and a reading per document,
so extraction is two calls per document); uploads make no model call; cached input ranged
47,488 to 67,456 of about 83,000 tokens, which moves the cost between $0.026 and $0.039. Assumption:
the API's `input_tokens` includes the cached ones (the usage detail lists them as a part of it).
Not measured: a spend-matching or peer-search session (they add embedding and judge calls), and a
hosted run.

