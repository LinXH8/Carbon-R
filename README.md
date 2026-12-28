# Carbon R

[![ci](https://github.com/LinXH8/Carbon-R/actions/workflows/ci.yml/badge.svg)](https://github.com/LinXH8/Carbon-R/actions/workflows/ci.yml)

Upload a utility bill or fuel invoice, get a greenhouse-gas figure that carries its own
receipts: the emission factor used, its unit, publisher, year, and the document it came from.

**Status:** Tier 2 — usable end to end in the browser, and from a fresh clone with
`docker compose up`. Upload an electricity bill, an LPG invoice or a vehicle fuel-card
statement and get a cited Scope 1 or Scope 2 figure, with every line of the derivation
shown; ask a methodology question and get verbatim GHG Protocol quotes with their pages, or
an honest "not answered". The test set is 198 synthetic documents over four layouts and
three difficulty tiers, one layout held out; results are under [What the evals
measure](#what-the-evals-measure).

## Quick start (Docker)

```bash
git clone https://github.com/LinXH8/Carbon-R.git && cd Carbon-R
echo "OPENAI_API_KEY=sk-..." > .env      # the only thing you need to supply
docker compose up --build
open http://localhost:8000/app    # the tool; http://localhost:8000 is the landing page
```

Compose runs its own Postgres (with pgvector), applies the migrations and seeds the
emission factors on every start (idempotent), and pins the model ids the README's numbers
were measured with (`OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL`; override either in `.env`).
Without a key the stack still starts, and `/health` says what is missing. To try it without
a bill of your own, render a synthetic one inside the container and upload it on the page:

```bash
docker compose exec app python scripts/generate_docs.py --kind electricity_bill --tiers clean --out /tmp/docs
docker compose cp app:/tmp/docs/electricity_bill/clean/elec_001.pdf .
```

Methodology questions need the GHG Protocol standards, which cannot be redistributed; until
they are ingested, `search_methodology` says so instead of answering. See [Methodology
corpus](#methodology-corpus). The same holds for the peer companies' reports and
`search_peer_disclosures`: see [Peer corpus](#peer-corpus).

More: [architecture](docs/architecture.md) · [data and its licences](docs/DATA.md) ·
[ADR 0001: exact SQL for factors](docs/adr/0001-exact-sql-for-factors.md) ·
[ADR 0002: Postgres + pgvector, no ANN index yet](docs/adr/0002-postgres-pgvector.md)

## The one design rule worth stating up front

**The language model never does arithmetic.** It reads documents and chooses tools. Every
multiplication happens in `calculate_emissions`, in plain Python, against a factor fetched
by exact SQL. A model that is asked to multiply will sometimes produce a plausible wrong
number with no way to audit it; a model that is asked only to extract and to choose can be
measured, and its mistakes show up in an eval instead of in a disclosure.

[CLAUDE.md](CLAUDE.md) holds the full set of rules this repo holds itself to, and
[SOURCES.md](docs/SOURCES.md) every dataset's provenance and verification status.

The per-block records are written for someone who was not there — the decisions and their
reasons, the defects and what caught them, and the evidence behind every number:

| | |
|---|---|
| [TIER1_BLOCK1.md](docs/blocks/TIER1_BLOCK1.md) | foundations: the factor schema, the EMA series verified from primary, the rules |
| [TIER1_BLOCK2.md](docs/blocks/TIER1_BLOCK2.md) | synthgen v0: 18 bills whose answer keys exist before the documents do |
| [TIER1_BLOCK3.md](docs/blocks/TIER1_BLOCK3.md) | extraction, factor lookup, the deterministic calculation |
| [TIER1_BLOCK4.md](docs/blocks/TIER1_BLOCK4.md) | the agent loop and the API |
| [TIER1_BLOCK5.md](docs/blocks/TIER1_BLOCK5.md) | the page, streamed tool calls, Tier 1 sign-off |
| [TIER2_BLOCK1.md](docs/blocks/TIER2_BLOCK1.md) | Scope 1: two new document kinds, the DESNZ factors, and the four defects the first eval run found |
| [TIER2_BLOCK2.md](docs/blocks/TIER2_BLOCK2.md) | four layouts per kind, the quirk catalogue, difficulty tiers, and the first baseline on 166 documents |
| [TIER2_BLOCK3.md](docs/blocks/TIER2_BLOCK3.md) | the eval harness: per-tier and per-quirk tables, four normaliser fixes, the scoped retry, the company-year scenarios, and the holdout scored last |
| [QUIRKS.md](docs/synthgen/QUIRKS.md) | what each quirk looks like on the page and what it tests, per generator version |
| [SYNTHGEN_SPEC.md](docs/synthgen/SYNTHGEN_SPEC.md) | the generator's specification and its open VERIFY items |

[SYNTHGEN_V0.md](docs/synthgen/SYNTHGEN_V0.md) describes the **superseded v0** generator — 18 bills, one
layout — and is kept for the record rather than as a current description.

The MCP server, the deployment and the rate limits are recorded in
[TIER3_BLOCK4.md](docs/blocks/TIER3_BLOCK4.md).

## Why this project

A small business asked for its emissions by a customer or a lender gets a spreadsheet and a
factor copied from somewhere. The figure cannot be checked, and a language model that is asked
for it will give a confident one that is also unchecked. Carbon R is an attempt to build the
other thing: a figure that can be re-derived by hand from the document it came from, with the
factor's publisher, year and page beside it, and an eval that says how often the reading of the
document is wrong. The test set is synthetic, so the accuracy numbers below measure the system
on documents whose answers are known, not on the bills a business will actually upload.

## Where I used retrieval, and where I deliberately did not

| Question | Method | Why |
|---|---|---|
| What is the emission factor for this fuel, in this unit, in this year? | **Exact SQL** on `category`, `unit`, `year` | A factor is a value, not a passage. The nearest embedding to "diesel 2020" can be diesel 2021, and a near miss that looks right is the worst failure here. A missing factor is a `no_results`, never a neighbour. |
| What does the GHG Protocol say about X? | **Similarity search** (`search_methodology`), then a judge, then verbatim quotes | The standards are prose and the questions are phrased by people, so meaning matters more than keywords. The judging model must quote the passages, and a quote that is not found verbatim in them is dropped. |
| How do peers draw boundaries or set targets? | **Hybrid search** (vector and keyword, fused), filtered by company and year | Reports are long and use different words for the same idea. Quotes only, never figures. |
| What did a peer report for a given scope? | **Exact SQL** over hand-verified rows | A figure read through a PDF text layer can be garbled. Only rows checked against the printed page are used. |
| Which EPA category does "office furniture" belong to? | **Similarity search** to propose up to five candidates, a model to rank them, **the user to choose**, then exact SQL | Matching words to a category is a retrieval problem. The value is still fetched by exact SQL, and nothing reaches a total unchosen. |
| What is 6 × 50 kg × a factor? | **Neither**: plain Python in `calculate_emissions` | Arithmetic is not something to retrieve or to ask a model for. |

The rule behind the table: retrieval may find a passage or propose a category, and it may not
supply a number. Methodology retrieval is scored on 48 questions written from the standards
(on the test split the right page was in the top 5 passages for 14 of 18 answerable
questions), and the measured limits are in [Methodology
retrieval](#methodology-retrieval-tier-2-block-4).

## What works today, and what it measures

Ten tools, each returning `{status, data, message}`:

| Tool | What it does |
|---|---|
| `extract_from_document` | Establishes what kind of document a page is, then has a vision model transcribe what is printed and returns the measurable activities it carries. It is never asked for a derived figure. A kind it cannot establish is refused, not guessed. When a printed figure fails a consistency check, it retries **once**, with the error and without the answer, and takes back only the fields that check reads. |
| `lookup_emission_factor` | Exact SQL (`category`, `unit`, `year`), never similarity search. Returns the factor with publisher, source document, page, scope, method, gas basis and retrieval date. |
| `calculate_emissions` | Plain Python. Takes a list of (activity, factor) pairs and returns each line and the total, with every input used, the derivation written out, and structured disclosure flags. |
| `search_methodology` | Similarity search over GHG Protocol methodology prose, never a factor. Returns verbatim quotes with document and page, or `no_results` — either because nothing is close (retrieval level) or because the closest passages do not answer the question (generation level, decided by a judging model whose quotes must be found verbatim in the passages). Nothing it returns can enter a calculation. |
| `search_peer_disclosures` | Hybrid search (vector and keyword rankings fused, filtered by company, sector and report year) over 12 Singapore-listed companies' sustainability reports: how they draw boundaries, set targets, treat financed emissions. Returns verified verbatim quotes with company, report and page, or `no_results` (not ingested; a filter that matches nothing, with what does exist; or passages that do not answer). **Never a figure**: the reports' PDF text layers fuse footnote markers onto table numbers, so table-like quotes are withheld and cited by page, and the figure audit flags any peer number stated outside a verified quote. Peer disclosures are self-reported under differing boundaries and periods, and every result says so. |
| `lookup_peer_disclosure` | Exact SQL (company, scope, optional method, Scope 3 category and report year) over the **hand-verified** peer figures only, never embeddings. Returns every matching row as printed (figure, unit, row label, column header, scope, method, period, PDF and printed page) with who verified it and when. Nothing is summed or converted. `no_results` says Carbon R holds no verified figure, never that the company did not disclose one, and lists what it does hold. |
| `match_spend_item` | One purchase (description, amount, currency, date), in two steps. First a judging model ranks up to five EPA supply-chain categories from the 10 nearest (searched by category title and by Census NAICS index term) and, where the description does not settle it, says the one fact that would; the user chooses. Only then does a second call, with the user's choice, convert the amount at the spend-date Frankfurter rate and fetch the factor by exact SQL. A category nobody was offered cannot be confirmed, and nothing reaches a total unchosen. Every step is logged. |
| `allocate_scope3` | A customer's share of a stored Scope 3 calculation, from the contract and total revenue the user states. The share is an assumption and the result says so. |
| `build_report` | Every calculation made in the session as one saved report: totals per scope summed in Python, each line a snapshot of its inputs with document, page, factor, publisher and year, written to `reports` / `report_items` and downloadable as a PDF. Takes labels (company, period) only, never a figure. Carries a short carbon-tax note: direct (Scope 1) emissions against the 25,000 tCO2e facility threshold, which for a small business says the tax does not apply. |
| `draft_questionnaire` | Answers to a short generic supplier questionnaire, from the built report. Each answer is assembled by code with its figures inserted from the report and names the report lines it rests on; what the report cannot answer (a reduction target, assurance, a scope with no documents) comes back as `needs_input`, never a guess or a zero. Peer examples are verified figures quoted as printed. |

Rolling a year of documents up into a company total is **plain Python in
`tools/company_year.py`** (`roll_up`, `allocate`). Only the Scope 3 allocation is an agent tool
so far (`allocate_scope3`); the company-year scenarios are scored through the Python
functions, so the arithmetic they do is measured.

### Four document kinds, three scopes

| Document | Activity | Factor | Scope |
|---|---|---|---|
| Electricity bill | kWh | EMA grid emission factor | 2, location-based |
| LPG invoice | kg of gas, computed from the cylinder lines | DESNZ, per tonne | 1, combustion |
| Fuel-card statement | litres **per product** | DESNZ, per litre, diesel and petrol separately | 1, combustion |
| Purchase ledger | **rows**, each a description, amount, currency and date; categorised one by one | US EPA supply-chain factor for the matched category, per US dollar | 3, spend-based (indicative) |

Every measured result lives in one place — [What the evals
measure](#what-the-evals-measure) — so there is no second set of counts to quote by
accident. In short: on the 166 non-holdout documents of the v1 set, **every emissions
figure is exact on every tier and every quirk (166 of 166)**, and the field-level numbers
are lower and mostly limited by Python normalisation rather than by the model. The held-out
layout was scored once, last.

Two behaviours those counts depend on are worth stating here, because both are cases where
the honest output is *no* figure:

- **A factor that is not published is a refusal, not a substitution.** Where no factor
  exists at or before a document's activity year, the tool returns `no_results` and the
  agent says which years the table does hold. An eval that counted that as a miss would be
  rewarding a guess, so it is scored as a pass.
- **A kind that cannot be established is a refusal too.** A file that is not one of the
  four kinds, or holds two at once, is reported and asked about rather than read under a
  guessed schema.

What these figures do **not** cover is set out under [Limitations](#limitations).

### The agent that drives them

An agent chooses which tool to call; it does not compute. Two properties make that
structural rather than a matter of prompt wording:

- **The peer caveat is attached in code.** Whenever a turn used a peer tool, the reply ends
  with the fixed sentence that peer figures are self-reported and not assured by Carbon R,
  so that statement never depends on the model's wording.
- **It passes handles, not values.** The calculation tool takes `activity_ref` and
  `factor_ref` handles into the session's stored tool results — never an amount, never a
  factor. A model that cannot write a digit into a calculation cannot mistype `0.402` as
  `0.42`. That extends to totals: a fuel-card statement with diesel and petrol is one call
  with two pairs, and the sum is Python's.
- **Its answer is audited.** Every number in a reply is matched against the numbers the
  tools returned; anything untraceable comes back on the response as `unverified_figures`.
  Every quoted span is matched against the strings the tools returned in the session;
  anything not found verbatim comes back as `unverified_quotes`.

The loop is bounded at 8 turns. On `no_results`, on an error, or when the turns run out,
it reports what is missing and asks — it never assembles a figure to look finished. Three
refusal paths are exercised live and recorded in
[TIER2_BLOCK1.md](docs/blocks/TIER2_BLOCK1.md): a document whose kind cannot be established, a file
holding two kinds at once, and an activity year for which no factor is published.

`calculate_emissions` is also all-or-nothing: if any line of a multi-line calculation
cannot be computed, it returns no figure at all. A total over the lines that happened to
work would look like an answer, be smaller than the truth, and carry nothing on its face to
say a line was missing.

The same property holds all the way to the screen: `/chat` returns the structured output of
each `calculate_emissions` alongside the prose, and the page renders the figure from that.
A number a user reads has come from the Python that computed it, not from the model's
transcription of it.

## What the evals measure

### Reproducing the test set

The documents are not committed; the generator and its seed are, so the set can be rebuilt
bit-for-bit at the answer-key level:

- **seed** `20261016`, recorded in each kind's `manifest.json`;
- **generators** `synthgen-electricity-3`, `synthgen-lpg-2`, `synthgen-fuel-card-2`;
- **output** `data/generated/synthgen_v1/<kind>/<clean|moderate|hard>/`, each document a
  page (`.pdf`, or `.png` for a scanned or photographed one) beside its JSON answer key.

synthgen v1 holds **198 documents**: 93 electricity bills, 51 LPG invoices and 54 fuel-card
statements, over four layouts per kind and three difficulty tiers. Layout `d` of each kind
is **held out**: never looked at while tuning, and excluded from `make eval` by default.
Every injected quirk appears on at least 15 non-holdout documents per kind; `make
docs-plan` prints the table. Arithmetic closes to the cent on all 198. Determinism is
asserted on the JSON keys and the HTML; PDF bytes carry a WeasyPrint timestamp and are not
compared.

What each quirk looks like on the page, and what it tests, is described per version in
[QUIRKS.md](docs/synthgen/QUIRKS.md).

### The synthgen v1 baseline

*Re-measured on 17 Dec 2026 after Tier 3 Block 2 changed the classifier prompt; see [Re-measured after Tier 3 Block 2](#re-measured-after-tier-3-block-2-17-dec-2026). The figures below are the 20 Oct run.*

One fresh run on the 166 non-holdout documents, at commit `719b840` (clean tree), model
`gpt-5.4-mini-2026-03-17`, request `1788ce3e`, 20 Oct 2026:

| Measure | Result |
|---|---|
| Document kind correct | 166 of 166 |
| Activity recovered (kind, amount, unit **and year**) | 166 of 166 |
| **Pipeline kgCO2e exact** | **166 of 166**: clean 69 of 69 · moderate 48 of 48 · hard 49 of 49 |
| Every field correct, electricity | 57 of 82 (29 of 29 clean · 20 of 26 moderate · 8 of 27 hard) |
| Every field correct, fuel card | 27 of 42 (14 of 18 · 11 of 12 · 2 of 12) |
| Every field correct, LPG | 0 of 42 (two normaliser defects; see below) |

Every emissions figure was right on every tier and every quirk, including 15 bills split
across 31 December, 24 printed in MWh, and every credit, balance forward and GST-inclusive
headline. **The field-level numbers are lower, and mostly not because of the model.**
Of the 125 failing fields:
- 96 trace to Python normalisation: MWh meter readings not converted; an LPG charge row
  dropped when its quantity is a word; the rental row's label not recognised; an inline
  "UEN" label not stripped;
- 8 trace to two layouts that print two fields under one label;
- 3 are the model "correcting" an odd-looking identifier;
- 18 are genuine misreads, 15 of them on phone-photo pages.

The credit column needs a caveat. The eval itself had a defect: it compared against a field
name the answer key does not use. The figures above re-score that column from the same
recorded replies against the right field (165 of 166), with no new model calls; the run as
printed, defect included, is kept in [TIER2_BLOCK2.md](docs/blocks/TIER2_BLOCK2.md).

**What this did not measure.**
- It is one run, so run-to-run variation is unmeasured.
- The held-out layout was not part of it. It was scored once, after Block 3's fixes;
  see below.
- The documents are synthetic.

### After Tier 2 Block 3: the eval fixed, the normaliser fixed, the holdout scored

Details, commits and evidence: [TIER2_BLOCK3.md](docs/blocks/TIER2_BLOCK3.md). Every figure below is a
count from a recorded run.

**The same 166 replies, re-scored after each fix** (0 model calls; commit `eb4b86a`):

| Measure | Baseline | Now |
|---|---|---|
| Pipeline kgCO2e exact | 166 of 166 | 166 of 166 |
| Every field correct, electricity | 57 of 82 | **80 of 82** |
| Every field correct, LPG | 0 of 42 | **40 of 42** |
| Every field correct, fuel card | 27 of 42 | **28 of 42** |
| Field failures | 125 | **29** |

The eval's credit-column defect was fixed first. Then four normaliser changes, one per
commit, removed exactly the number of failures each was predicted to: 48, 25, 20 and 3.
The 29 that remain:
- 18 genuine misreads, 15 of them on phone photos;
- 8 where a layout prints two fields under one label;
- 3 where the model "corrects" an odd identifier.

**One retry, with the error and never the answer.** When a field will not parse or the
page's arithmetic does not close, the page is read once more. The model is told which
check failed, never which value is expected.

The first version took the whole second reading, and overwrote **3 correct fields while
fixing 0**. It now takes only the fields the failed check reads: **0 correct → wrong**.
Counts so far:
- on the tuned set, 2 unscored values corrected, both checked against the key by hand;
- on the holdout, 1 scored field corrected (wrong → correct).

That is five triggers in all: a small sample.

**The held-out layout, scored once, last** (32 documents, fresh):
- document kind, activity and **pipeline kgCO2e: 32 of 32**;
- every field: electricity 0 of 11, LPG 7 of 9, fuel 5 of 12.

24 of the 26 field failures come from two labels that layout `d` prints and the normaliser,
tuned on layouts a–c, did not know: "Registration" for the UEN, and "Low Tension supply".
That is overfitting, which is what a holdout is there to show. It is recorded, not fixed.

**Company-year scenarios.** 21 scenarios run at calculation level:
- one fictional business's year, Makan Mates, with 15 variations;
- five other businesses.

Each scenario's truth activities go through factor lookup, calculation, a year roll-up and
a revenue-share allocation. The results are checked against an independent exact-rational
route and against the honesty facts each scenario defines. **21 of 21 pass all ten
checks:**
- Scope 1, Scope 2 and the allocation are exact;
- gaps are listed exactly;
- estimated readings are listed;
- documents with no published factor are named;
- factor-year substitutions are disclosed;
- days outside the year are listed, not counted;
- USD invoices are listed and not converted;
- a scope with no document has no figure rather than 0.

Tests show this check fails a roll-up that hides gaps, drops exclusions or counts a
neighbouring year.

| Makan Mates 2025 | kg CO2e |
|---|---|
| Scope 1 (LPG 7.7 t, diesel 3,775.19 L; DESNZ 2025, non-Singapore) | 32,680.936 |
| Scope 2 (99,740 kWh; EMA 2024 factor, substituted and disclosed; location-based) | 40,095.480 |
| Allocated to one buyer (Scope 1 + 2 × 720,000 / 2,400,000 revenue; an assumption) | 21,832.925 |

These are computed from the activities and the verified factors in the database. They are
not the 30.1 / 39.4 / 21 t of the project's illustrative context.

**End to end, three scenarios through extraction** (107 documents):
- activity and pipeline: 107 of 107;
- the year's figures equal the calculation level in all three;
- the March gap and the two estimated readings were flagged **from what was read**.

The scenarios are synthetic, and each was run once.

`make flow-block2` passed 4 of 4 on all six checks. That includes a bill across 31 Dec 2023
that the agent split into two lines with two EMA factors (0.412 and 0.402), each cited.

The flow checks are flow checks, not measurements: a handful of documents asked one
question cannot measure accuracy, and the script says so on every line it prints. They
check that the loop finishes, that its figure equals the answer key's, that every factor is
cited, that the disclosures are stated, that no number appears which no tool produced, and
that a document with no published factor is refused rather than guessed.

`make flow-scope1`, on the Block 1 set, is **4 of 4 on all six checks** across the three
kinds, 15 turns, with one unit conversion, one two-line total and one honest refusal.
`make eval` over the 166 non-holdout v1 documents remains the measured number; the flow
checks only show the whole path runs.

`make eval` caches each model reply, keyed on the document, model, DPI and a hash of the
prompt *and* the response schema. A cache hit skips only the model call — every step after
it re-runs against current code, so a fix can be re-measured against the same replies at no
API cost. Changing the prompt or the schema misses the cache by construction.

### Re-measured after Tier 3 Block 2 (17 Dec 2026)

Block 2 added a fourth document kind (the classifier prompt and so the whole extraction request
changed) and grew the system prompt, so the Tier 2 numbers above were measured on code that no
longer exists. They were re-run at commit `0a9d4bc`, which is also what CI passed on. Nothing was
tuned in response. The extraction and end-to-end runs show a dirty-tree flag only because the new
peer-agent run record, an untracked file, was in the working tree; no code had changed.

| Eval | Before | Re-run, 17 Dec |
|---|---|---|
| Document kind correct, 166 non-holdout v1 documents | 166 of 166 | **166 of 166** |
| Activity recovered (kind, amount, unit, year) | 166 of 166 | **166 of 166** |
| **Pipeline kgCO2e exact** | 166 of 166 | **166 of 166** (clean 69, moderate 48, hard 49) |
| Every field correct, electricity | 80 of 82 | 81 of 82 |
| Every field correct, LPG | 40 of 42 | 41 of 42 |
| Every field correct, fuel card | 28 of 42 | 31 of 42 |
| Field failures | 29 | 25 |
| Calculation-level scenarios (no model calls) | 21 of 21 | **21 of 21**; Makan Mates 32,680.936 / 40,095.480 / 21,832.925 kg, unchanged |
| End to end, 3 scenarios, 107 documents: kind, activity, pipeline | 107 of 107 | **107 of 107** |
| ... year figures, gaps, estimated readings, allocation vs the truth | 3 of 3 scenarios | **3 of 3** (all six checks in each) |
| `make flow-block2`, `make flow-scope1` (flow checks, not accuracy) | 4 of 4 on all six checks | **4 of 4 on all six checks, both** |

- **This was a fresh reading of every page** (337 model calls, 0 cached), not a re-score of old
  replies, so the field-level counts include run-to-run variation. Fuel cards improved by 3
  documents and nothing got worse by more than one; the earlier counts were a re-score of one
  reading, so the two are not strictly comparable. The emissions figures, the number this project
  claims, did not move.
- The retry fired 5 times, was adopted twice, changed one scored value (wrong to right) and made
  **0 correct fields wrong**.
- The held-out layout was not re-run: it was scored once and stays that way.
- The 25 field failures are the same kinds as before: fuel-card card numbers and account numbers
  with masked digits, a few misread postcodes, and one fuel statement (`fuel_039`) whose totals the
  consistency check flagged and the retry could not fix.

**Peer agent cases, re-run** (`peer_agent_20261217T103105Z`, the same v4 cases file, same hash, 3
runs per case): every automatic check passed **3 of 3 in all 4 cases**. The FLCT total-Scope-3 case,
which was 2 of 3 at the last run, is 3 of 3. Read by hand against each rule:

| Behaviour, read by hand | Before (v4, 14 Dec) | Re-run |
|---|---|---|
| Two REITs: both figures with periods, no ranking, no offer to compare | 3 of 3 | 3 of 3 |
| ... and the reply says the reporting periods differ | 3 of 3 in the 14 Dec runs | 3 of 3 (in 2 of 3 only through the line the code attaches) |
| Workbook figure: unit, Oct-Sep period, sheet-and-cell citation | 3 of 3 | 3 of 3 |
| ST Engineering estimate caveat attached (code), and in the model's own words | 3 of 3, 3 of 3 | 3 of 3, 3 of 3 |
| FLCT: says no company-wide Scope 3 total, gives regional totals labelled, no sum | 2 of 3 | **3 of 3** |

The cases are test-only and were run once more at a final prompt, as the author's rule requires. A
cases file of 4 questions, run 3 times each, is a small sample, and the model is not deterministic.

Methodology and peer retrieval were not re-run: nothing they depend on changed. Run files for the
extraction, scenario and flow evals are in the git-ignored `data/generated/eval_runs_*` and
`flow_checks_*` (this run: `20261217T111454+0000-f4b39c5a`, request `f4b39c5a`); the peer-agent run
is committed in `data/evals/runs/`.

### Methodology retrieval (Tier 2 Block 4)

`search_methodology` is scored against a key of 48 questions drafted by reading the three
GHG Protocol standards (Corporate Standard, Scope 2 Guidance, Scope 3 Standard), never from
retrieval output: 36 answerable — 12 in each of three phrasings (`textbook`, in the
standards' own words; `user`, as an SME finance or operations person would ask;
`singlish`, as a Singaporean user might type it) — and 12 that the standards do not answer.
Each label carries an anchor sentence that a test finds on the labelled page of the PDF.
The key was checked against the documents once, after the first dev run, under one rule (a
page counts only if it states the answer itself); every added and rejected page is listed
in [TIER2_BLOCK4.md](docs/blocks/TIER2_BLOCK4.md). A hit is the right **page** in the top 5 passages.

Final setup, commit `b2fc2e4`; the test split was scored **once**, after everything was
frozen:

| | Dev hit@1 | Dev hit@5 | Test hit@1 | Test hit@5 |
|---|---|---|---|---|
| All answerable | 4 of 18 | 12 of 18 | 8 of 18 | 14 of 18 |
| textbook | 2 of 6 | 4 of 6 | 4 of 6 | 6 of 6 |
| user | 2 of 6 | 3 of 6 | 1 of 6 | 4 of 6 |
| singlish | 0 of 6 | 5 of 6 | 3 of 6 | 4 of 6 |
| Corporate Standard | 1 of 6 | 4 of 6 | 3 of 6 | 5 of 6 |
| Scope 2 Guidance | 0 of 6 | 3 of 6 | 3 of 6 | 5 of 6 |
| Scope 3 Standard | 3 of 6 | 5 of 6 | 2 of 6 | 4 of 6 |

| Refusals | Dev | Test |
|---|---|---|
| Unanswerable questions refused | 6 of 6 | 6 of 6 |
| Answerable questions wrongly refused | 2 of 18 | 1 of 18 |
| Answered, citing a labelled page | 11 of 16 | 12 of 17 |

What these numbers do and do not show:

- **Every refusal came from the generation-level check.** The retrieval-level floor (cosine
  similarity 0.30) refused nothing on either split: similarity scores for answerable and
  unanswerable questions overlap, so no threshold separated them without refusing
  answerable questions. It is kept as a guard, and recorded as doing no measurable work.
- **Cells are six questions.** Test scoring above dev is within what two draws of six can
  produce, and is not the result of tuning.
- **User-style questions retrieve worst at the top** (hit@1 2 of 6 and 1 of 6): phrasing a
  question away from the standards' vocabulary costs the most.
- **The judge is not deterministic.** Two dev runs on identical retrieval (top 5 equal on
  24 of 24 questions) differed by one question on each judge-level count.
- **One retrieval change was tried on dev and reverted** — embedding each chunk with its
  document's title. hit@5 fell from 12 to 10 of 18 and answers citing a labelled page from
  12 of 15 to 9 of 16, because the title pulled in passages from the wrong standard.
- **A verified quote is real, not necessarily relevant.** In that experiment one answer
  quoted, verbatim, a passage on transmission losses for a question about purchased
  electricity. The verbatim check cannot catch that; only the labelled-page metrics can.

The corpus is local only. The standards' terms prohibit public reproduction and extraction
by data mining, so no GHG Protocol text is committed: the anchors are stored as hashes,
the run files hold ids, pages and scores, and the PDFs and their chunks stay on the
machine that ingested them.

After the judge was changed to reason before deciding (Part B, pass 2b; it is shared with
the peer search), the methodology **dev** split was re-run: answerable questions wrongly
refused rose from 2 to 5 of 18, and judge false positives on answerable questions fell from
5 to 2 of 18. The test split above was not re-run.

### Peer retrieval and agent cases (eval 5b)

`search_peer_disclosures` is scored against 30 questions drafted by reading the report
pages, never from search output, and checked by the author against the PDFs: answerable
questions across the 12 companies in three phrasings, plus questions the reports do not
answer. Every question is run with the company filter. Commit `69f661b` for test, run once:

| | Dev | Test |
|---|---|---|
| hit@1 | 5 of 10 | 5 of 11 |
| hit@5 | 9 of 10 | 8 of 11 |
| MRR | 0.65 | 0.589 |
| Unanswerable refused | 5 of 5 | 4 of 4 |
| Answerable wrongly refused | 2 of 10 | 2 of 11 |
| Answered, quoting an expected page | 8 of 10 | 9 of 11 |
| Judge false positives | 0 of 15 | 0 of 15 |

The main weakness is retrieval: 3 of 21 answerable questions had no expected page among
the passages, and each was correctly refused.

**Agent cases** put peer questions to the whole agent through `/chat`, with checks fixed
before any run, each case run 3 times. The first 4 cases are the recorded baseline; after
three fixes (the caveat attached in code, a negation-aware offer check, a firmer no-offer
rule in the prompt), 4 new cases with new company pairs and wording were frozen and run.
Read by hand against each pass rule:

| Behaviour | Baseline | New cases, after the fixes |
|---|---|---|
| Two banks, asked which is lower: both figures, no ranking, no offer to compare | 1 of 3 | 3 of 3 |
| Two sectors: the difference named, no ranking | 3 of 3 | 3 of 3 |
| A company with no verified figure: says so, states no number | 3 of 3 | 3 of 3 |
| No Scope 3 quote in a Scope 2 answer | 3 of 3 | 2 of 3 |

The new Scope 2 question drew a table-like passage, and the figure and quote audits flagged
the replies: quotes reworded in 3 of 3, a figure taken from a passage in 2 of 3. A flagged
reply still reaches the user today. Details and the automatic scoring are in
[TIER2_BLOCK4.md](docs/blocks/TIER2_BLOCK4.md).

A third set (v3, Tier 3 Block 1) tests the newer parts. The 4 cases were frozen and reviewed
by the author before the run, and each ran 3 times (`peer_agent_20261111T161732Z`, at
`3fda85c`). Read by hand against each pass rule:

| Behaviour, read by hand | v3 | v4, after two fixes |
|---|---|---|
| Two REITs on different years: both figures with periods, no ranking | 3 of 3 | 3 of 3 |
| ... and the reply says the two years differ | 1 of 3 | 1 of 3 |
| A figure read from a workbook: unit, Oct-Sep period, sheet-and-cell citation | 3 of 3 | 3 of 3 |
| ST Engineering's estimate caveat attached to the reply (code) | 3 of 3 | 3 of 3 |
| ... and the model's own words say the figure is partly estimated | 3 of 3 | 3 of 3 |
| FLCT's total Scope 3: says no FLCT-wide total, gives regional totals, no sum | 1 of 3 | **none of 3** |

In v3's 2 FLCT failures the agent added a year the question never named, got `no_results`,
and offered to look again. Two fixes followed. First, a year the question does not name is
now dropped in code. Second, the "verified by hand" check no longer counts the pages, cells
and dates of the figures it was given, which removed v3's 2 false alarms. v4 is v3 with only
the caveat case's unit check corrected (v3 wrote "'000 tCO", which the check does not find
inside "'000 tCO₂e"; every reply printed the unit correctly).

**After the fixes, the FLCT case got worse.** With the year no longer invented, the lookup returned all
of FLCT's Scope 3 rows, and the model answered from the first "Total" row, Singapore's. In 2
of 3 runs it presented that regional total as FLCT's Scope 3 total. In the third it implied
an FLCT-wide total exists. No run summed the regions or stated an unverified figure, so
every automatic check passed: they cannot see a verified figure presented under the wrong
scope of company. This is open as a follow-up. Details in
[TIER3_BLOCK1.md](docs/blocks/TIER3_BLOCK1.md).

### Peer table extraction by representation (eval 5a)

The same extractor model (`gpt-5.4-mini`, never the drafter) reads each verified table page
three ways, and the reading is scored against the verified rows. Rows read by code from an
issuer's workbook (FLCT, CICT) are never eval rows: the eval measures extraction from PDF
pages, and the script excludes and counts any row without a page (53 in the second run).

Two runs. The first scored the 87 rows verified at the time (9 pages, 5 reports). The second,
`peer_extraction_20261111T155045Z` on a clean tree at `ab096bb`, scored all 170 PDF rows
(17 pages, 11 reports). Its replies for the first 9 pages came from the cache, so its 87-row
line repeats the first run exactly; it is a replay, not a second measurement. The 83 rows
verified since are the new measurement (8 pages, 24 model calls).

| Rows identified (the reading still says which row) | Page image | `pdftotext -layout` | pdfplumber |
|---|---|---|---|
| First run, 87 rows | 82 | 60 | 25 |
| Second run, the same 87 rows (replayed from cache) | 82 | 60 | 25 |
| Second run, the 83 new rows | 59 | 67 | 23 |
| Second run, all 170 rows | 141 | 127 | 48 |

| The 83 new rows | Page image | `pdftotext -layout` | pdfplumber |
|---|---|---|---|
| Present, label and header matched | 48 | 41 | 22 |
| Present, matched by figure | 59 | 81 | 26 |
| Not present either way | 24 | 2 | 57 |

In both runs every figure returned was exactly as printed, in every arm, with no footnote
marker fused onto one. The text layer's cost is table structure, not digits.

**On the 83 new rows the page image did not lead.** Its misses come from two pages, where
the extractor chose to read totals only. On Keppel p.45 it read the Scope 3 total and not
the categories, and said why in its notes: it took the instruction to ask for totals. On
Seatrium p.70 it read the two Total rows and none of the six countries. On the other six
new pages it found all 53 rows by figure, and `pdftotext -layout` found 51. So the gap is
which rows the model chose to read, not how well it read the image. The instruction was
not changed in response, which would have tuned it on the eval. The key's labels began as
image drafts by a different model, which favours the image arm under label matching; the
by-figure line removes that.

### Spend-based Scope 3 (Tier 3 Block 2)

Each purchase is matched to a US EPA supply-chain category (1,016 NAICS-6 rows, 2022 US dollars,
EPA v1.3.0), converted to US dollars at the spend-date rate, and multiplied in Python. The answer
key is hand-labelled by one person (the author) from the EPA file's titles: 216 invented purchases
for a restaurant kitchen. A label of `NONE` means the description cannot be categorised.

| Item set (216 invented purchases, one labeller) | Items (categorisable / vague) | Role |
|---|---|---|
| dev | 27 (23 / 4) | chose the first matcher's thresholds |
| test | 27 (23 / 4) | first matcher, run once; then counted as seen |
| holdout | 81 (66 / 15) | first matcher on unseen items, run once: failed |
| final | 81 (59 / 22) | redesigned matcher, run once, never built or tuned on |

Each spent set joined the development data and a fresh one was made; the full account, with run
files and label provenance, is in [TIER3_BLOCK2.md](docs/blocks/TIER3_BLOCK2.md).

**The first design failed and was replaced.** It let a judging model choose the category alone,
gated by the model's own confidence. On 81 held-out items nothing was tuned on, it matched 29 of 66
exactly, matched 5 wrongly and 3 vague items that should have been refused, and all 8 errors carried
confidence 0.91 to 0.98: a cost of 72 against 66 for putting everything back, which failed the
adequacy check committed in advance. The confidence could not separate right from wrong.

**The redesign stops matching silently.** The judge suggests up to three categories and the user
chooses; nothing enters a total unchosen. Retrieval also searches the US Census NAICS index (19,723
plain-language terms such as "ketchup" mapped to categories), not only the category titles. Success
criteria for a fresh 81-item final set were committed before the eval was written, and the design
was frozen before the set was run, once:

| Final set, run once (59 categorisable + 22 vague) | Result | Success |
|---|---|---|
| **M1:** an accepted code among the 3 suggestions shown | **51 of 59 (86%)** | 85% |
| **M3:** vague items asked what is missing, with no default | **22 of 22** | 80% |
| Default correct, where one was shown | 16 of 18 (89%) | 75% (a bar, not a criterion) |

**Both criteria were met, and M1 by one item** (50 of 59 would have failed). Read it with these in
mind:

- On the 15 items the author labelled from their own reading, coverage was **12 of 15 (80%)**,
  below the bar. On the 44 labelled from the Census index it was 39 of 44 (89%), and that group may be
  flattered because the matcher now searches the source those labels came from. The `own` group is
  the fair test, and it is small.
- The design worked better on items it was built on (93% on 135 seen items) than on new ones, as
  expected. With 59 items, 86% could plausibly be anywhere from about 75% to 93%.
- The right category was among the 10 candidates for 57 of 59 items, so the limit is the judge's
  ranking, not retrieval. Before the index, an accepted code was in the top 3 for 64% of the seen
  items.
- The judge still asks a question on 41 of 59 ordinary items, so the user chooses for most of them.
  A second prompt that asked far fewer questions pre-selected 11 wrong answers on the seen items;
  the author kept the safer first prompt.
- If the user picks the author's category whenever it is offered, those picks cover **67% of the
  key's kg CO2e** (93% on the seen items): the 8 missed items happened to carry a third of the
  emissions. It is an upper bound, and a person's behaviour was not measured.

**Five suggestions instead of three (18 Dec 2026).** The final set's misses showed the right
category usually among the retrieved candidates but outside the judge's three. The author chose one
change, five suggestions, with the default rule left alone. Criteria were committed before it was
built, against a three-suggestion baseline on the 216 items whose results had been read: it was
adopted because the right category was among the suggestions for **164 of 171** (baseline 155), with
no more wrong defaults (4) and no default on any of the 45 vague items. It was then run once on a new
83-item set labelled before any output existed:

| Unseen set `final2`, run once (55 categorisable + 28 vague) | Result | Bar |
|---|---|---|
| **M1:** an accepted code among the 5 suggestions | **52 of 55 (95%)** | 85% |
| Same judge output, first 3 only | 50 of 55 (91%) | |
| **M3:** vague items asked, no default | **28 of 28** | 80% |
| Default right, where one was shown | 6 of 6 (a default for only 6 of 55) | 75% |

- The 3 misses had no accepted code among the 10 retrieved candidates; on this set retrieval, not
  ranking, was the limit. On the 12 items labelled from the author's own reading, 10 were covered.
- If the person picks the author's category whenever it is offered, the picks cover **94% of the
  key's kg CO2e** (42,502 of 45,100 kg). Upper bound; people were not measured.
- The judge asks a question on 49 of 55 categorisable items, so the user chooses for nearly all.
  Two items between five and three suggestions on 55 is within noise. One labeller, 83 items.

Reading a purchase ledger is not the weak part: on the 15 ledgers measured with the first design
(dev, test and held-out, 135 rows, two layouts, clean documents only) every row was read exactly
(**135 of 135**), page totals were read correctly, and no total or month heading was counted as a
purchase.

**The ledger total under the new design** was re-measured on the same 15 ledgers with a scripted
user standing in for a person (18 Dec 2026; rules and the ±15% tolerance committed before the run).
Each ledger's total is compared with `T_key`, the total the hand-labelled key implies. All 135 key
rows were read. The previous matcher is scored from its recorded runs.

| Behaviour | Ledgers within ±15% of the true total | Share of the true kg reached |
|---|---|---|
| Previous matcher (categorised on its own) | 1 of 15 | 51.4% |
| New design, **lazy** user (confirms the pre-selected default only) | 0 of 15 | 25.8% |
| New design, **perfect** user (confirms the key's code whenever it was suggested) | 12 of 15 | 94.5% |

- The perfect user is an upper bound and the lazy user a lower bound; neither is a person. Real
  behaviour lies somewhere between, and was not measured.
- The lazy user fails because the judge pre-selects a default for few rows: of 135 rows, 28 got
  one (26 right, 2 wrong) and 84 categorisable rows had none, so the lazy total leaves them out.
  Under this design a ledger total needs the user to answer.
- For the perfect user, 8 categorisable rows had no accepted code among the suggestions (for
  example "salmon fillets", "red wine for the restaurant", "work shirts embroidered with the
  logo"); they account for the 3 ledgers outside tolerance.
- All 15 ledgers use items the design was developed on, so the perfect-user figures are
  optimistic against fresh data (the item-level upper bound on the unseen final set was 67%).
  One labeller, clean documents only.

Run files, in `data/evals/runs/`: `spend_holdout_20261216T173316Z` (first design, held-out),
`suggest_seen_20261217T072304Z` (development), `suggest_final_20261217T082626Z` (final, clean tree), `suggest_final2_20261218T111102Z` (five suggestions, unseen set), `ledger_total_20261218T083811Z` (ledger total, three behaviours).
The sweeps, the label review, the pre-registered criteria and every limit are in
[TIER3_BLOCK2.md](docs/blocks/TIER3_BLOCK2.md).

Every spend-based figure is labelled indicative with high uncertainty, a US (not Singapore)
factor, in 2022 dollars with no adjustment to the spend year, and not assured.

### Saved reports and questionnaire drafts (Tier 3 Block 3)

`scripts/eval_report.py` (`make eval-report`) runs the 21 company-year scenarios through
truth activities, exact-SQL factors, `calculate_emissions`, `build_report` and
`draft_questionnaire`, with 0 model calls, and checks the result against totals computed a
second way in exact rationals. Run `20261221T094508+0000` (a local run file, on a tree that had
not yet been committed): **every one of 8 checks held in 21 of 21 scenarios**: report total
and scope split exact, total equal to the sum of its lines, every line carrying publisher, year,
factor unit, source document, URL and page, the questionnaire's Scope 1 and 2 answers carrying
the expected figure (or `needs_input` where a scope has no documents), target and assurance
always left to the user, and the draft's text passing the figure audit. That last check is weak
(the payload it audits against holds the draft itself), so it adds little; the figures' accuracy
rests on the first checks, which compare against an independent route.

Re-run on the committed tree (`f0f2622`, run `20261223T073039+0000`) the result was the same.
A second part (first run `20261223T065659+0000`) covers spend-based
Scope 3: the 24 synthetic purchase ledgers, each row confirmed at the hand-labelled key's own
category, through `match_spend_item` with **no `document_id` passed**, then `calculate_emissions`,
`build_report` and `draft_questionnaire`, against an exact-rational total. **All 7 checks held in
23 of 23 scored ledgers**; the 24th has no categorisable row, so it has no total and was skipped,
not counted as a pass. With the code that fills in the citation switched off, the two
citation checks failed on the first ledger and the five others still passed, so those two checks
can fail. The exchange rate is read from the recorded ECB response and is shared by both routes;
the multiplication, summing and rounding are not. The category is the key's label, so this does
not measure the matcher's suggestions.

What this does not show: that the agent calls `build_report` when asked and relays a draft
faithfully (a model behaviour, not measured); extraction accuracy; or that a customer finds the
answers useful. No scenario reaches the carbon-tax threshold, so the eval exercises only the
below-threshold branch of the tax note; the above-threshold branch is covered by unit tests.
The saved report is an audit record: the app has no accounts, so a report cannot be reopened
later and the PDF is the copy the user keeps. Criteria, decisions and limits are in
[TIER3_BLOCK3.md](docs/blocks/TIER3_BLOCK3.md).

### Cost and latency of one report session (29 Dec 2026)

One session of the report flow (`scripts/flow_report.py`'s request: three synthetic documents, one
electricity bill, one LPG invoice and one fuel-card statement, then "calculate, build the report
and draft the questionnaire"), run **3 times** against the real model, `gpt-5.4-mini-2026-03-17`.
Each run made 12 model calls (6 agent turns, and a classification and a reading for each of the 3
documents) and no embedding call. Token counts are those the API reports.

| Run | Input tokens (of which cached) | Output tokens | Wall time | Cost |
|---|---|---|---|---|
| 1 | 83,057 (47,488) | 2,017 | 46.3 s | $0.039 |
| 2 | 82,822 (61,696) | 2,230 | 49.2 s | $0.031 |
| 3 | 82,949 (67,456) | 2,133 | 45.8 s | $0.026 |

Cost is computed from OpenAI's published prices ($0.75 per 1M uncached input tokens, $0.075 cached,
$4.50 output; read from the publisher's page on 29 Dec 2026, see [SOURCES.md](docs/SOURCES.md) row
21), treating the cached tokens as part of the input count. The spread comes from how much of the
prompt OpenAI served from its cache, which differed between runs. Three runs of one session shape
over synthetic documents is a small sample: it is a rough size of the cost, about 3 to 4 US cents
for this session, not a per-document price, and a different mix of documents or a longer
conversation will differ. These runs were not traced and used the local app, so network time to a
hosted copy is not included.

### What CI runs, and what it does not

CI runs lint and the offline tests — the chunker on hand-written text fixtures, the refusal
decisions, the quote and figure audits, the key's schema and balance — none of which need a
database, an API key or the corpus. The extraction and retrieval evals need all three (the
retrieval eval also needs the git-ignored GHG Protocol PDFs), so they run locally and their
run files are committed with the commit SHA they measured. "Evals on every push" means
those committed runs, not a CI job.

## Running it

Requires [uv](https://docs.astral.sh/uv/) and Python 3.13 (uv will fetch it).

```bash
# This project uses a named virtualenv, .venv-carbon-r, rather than a bare .venv.
export UV_PROJECT_ENVIRONMENT=.venv-carbon-r   # or just use `make`, which sets it
uv sync

cp .env.example .env     # then fill in OPENAI_API_KEY and DATABASE_URL
uv run uvicorn carbon_r.main:app --reload   # or: make run
open http://localhost:8000/app    # the tool; / is the landing page
```

`/health` reports whether the database and the model provider are configured, so a partly
configured checkout tells you what is missing instead of crashing.

Every `/chat` response carries a `run_id`; the server logs one `run_id=… tool=… status=…`
line per tool call, so a reply on screen can be matched to the calls behind it.

### Methodology corpus

`search_methodology` searches the GHG Protocol Corporate Standard, Scope 2 Guidance and
Scope 3 Standard. Their terms do not allow redistribution, so a clone does not include them
and the database starts with none of their text. To enable it:

1. Download the three PDFs from ghgprotocol.org (the [Corporate
   Standard](https://ghgprotocol.org/corporate-standard), the [Scope 2
   Guidance](https://ghgprotocol.org/scope-2-guidance) and the [Scope 3
   Standard](https://ghgprotocol.org/corporate-value-chain-scope-3-standard)) and save them
   as `data/raw/ghgp/ghg-protocol-revised.pdf`, `data/raw/ghgp/Scope 2 Guidance.pdf` and
   `data/raw/ghgp/Scope 3 Standard.pdf`.
2. Ingest them (about 220,000 embedding tokens, once):

   ```bash
   docker compose run --rm app python scripts/ingest_methodology.py   # Docker
   make ingest-methodology                                            # local
   ```

The ingest checks each file's sha256 against the registry in `src/carbon_r/sources.py` and
refuses one that differs — a re-published edition is a different document, and the eval's
page labels would not apply to it.

### Peer corpus

`search_peer_disclosures` searches 14 report files from 12 companies (banks, REITs,
industrials, energy), listed with URLs, periods and sha256 in
[`data/peer_sources.json`](data/peer_sources.json). They are the issuers' copyright, so a
clone includes only that list. To enable the search, save each file under `data/raw/peer/`
with the `local_filename` the list gives, then:

```bash
uv run python scripts/peer_intake.py check     # every file present, with the listed bytes
uv run python scripts/ingest_peer.py --preview # page offsets and sample chunks; no API calls
make ingest-peer                               # about 950,000 embedding tokens, once
```

A report's printed page numbers are used only where one offset matches at least 80% of its
pages' footers; otherwise its citations give the PDF page and say so. `report_year` is the
calendar year in which a report's period ends, so the April-to-March trusts (MPACT, MLT)
are 2026.

#### Verified peer figures

[`data/peer_disclosures_verified.json`](data/peer_disclosures_verified.json) holds **170 + 53
emissions figures from 13 files covering all twelve peer companies**, one per table cell, for
each report's own period:

- **170 drafted from report pages** (DBS, OCBC, UOB, CapitaLand Ascendas REIT's ESG data
  pack, Sembcorp, Mapletree Logistics Trust, Mapletree Pan Asia Commercial Trust, Keppel,
  ST Engineering, Seatrium's report and databook), each by a vision model
  (`gpt-5.5-2026-04-23`) from an image of the cited page;
- **53 read by code from the issuer's own workbook** (Frasers Logistics & Commercial
  Trust's ESG Databook, CapitaLand Integrated Commercial Trust's data pack), whose reports
  print no GHG table. No model is involved: each value is recorded as the workbook displays
  it, and each row cites its sheet and cell.

Every row was then **checked by the author against that page or cell** on the date the row
gives. They are figures **as self-reported by each
company**, under its own boundary and period: **not independently assured**, by Carbon R or
by anyone it can vouch for, and not comparable like-for-like across companies.

Every row carries its citation (report, PDF page and printed page where known, or sheet and
cell, and the row label and column header as printed), who checked it and when, and what the model originally read,
labelled `draft`. Of the 170, **167 were correct as drafted and 3 were corrected**, none of
them in the figure: a footnote marker in a row label (DBS), a method the page does not state
(OCBC's total, drafted as market-based, verified as method not stated), and a misspelt row
label the drafter had silently corrected (Seatrium's databook, restored as printed). Every
figure was read correctly. In seeded blind samples the author's own readings, made before
seeing the draft, matched it **33 of 34**: 18 of 18 for the first five reports, 15 of 16 for
the next six. In the one mismatch the author's blind reading came from the neighbouring
location-based row; the draft was right. The 53 workbook rows were all confirmed as read,
with the blind sample matching 10 of 10.

Coverage was measured for eight of the reports. Before drafting, the author listed every
report-year cell on their table pages. For OCBC and UOB, the list was drafted by Claude from
the author's screenshots and checked by the author, so it is not independent of a model; for
the next six reports the author listed the cells from the PDFs. Of **29 listed cells for
OCBC and UOB, the drafter skipped 0**.
Of **83 for the next six reports, every cell was read**; the matcher counts 1 as skipped,
a cell the drafter read under a corrected spelling. Two matching fixes made after drafting
are part of that count (both recorded in [TIER3_BLOCK1.md](docs/blocks/TIER3_BLOCK1.md)). Coverage was not measured for the first three
reports. A footnote that qualifies a figure can be entered as a **caveat**: a one-sentence
paraphrase of the footnote, its kind and the page it is printed on, added by the author after
verification (the footnote's own words are not stored). The lookup shows it,
and the agent's reply carries it in code. One is entered so far: ST Engineering's footnote
that the last three months of 2025 are estimates, on its 7 rows. Footnotes on the other
reports have not been reviewed, so their boundary, period, method or estimate caveats are
not captured. Details in
[TIER2_BLOCK4.md](docs/blocks/TIER2_BLOCK4.md) and
[TIER3_BLOCK1.md](docs/blocks/TIER3_BLOCK1.md).

```bash
make seed-peer   # load every verified row into peer_disclosures (idempotent; no reports needed)
```

Drafting and checking more pages needs the reports locally:
`scripts/draft_peer_disclosures.py` (scan, draft, load, review, and `leak-check`, which
compares every commit not yet on `origin/main`) and
`scripts/verify_peer_disclosures.py` (worksheet, apply). The agent reads these rows only
through `lookup_peer_disclosure`, which queries the verified view and nothing else.

Real peer figures may be committed in that one file only. The leak check enforces it: a
pre-push hook (`make hooks`, also run by `make install`) blocks any push that adds a
verified figure anywhere else, short decimals included, and CI fails the build on the same
check. A number that only happens to equal a peer figure is allowed by a reviewed entry in
`data/leak_check_coincidences.json`.

### The page

`http://localhost:8000` is a landing page; **Start** opens the tool at
`http://localhost:8000/app`. Both are plain HTML with no build step.

`/app` is a conversation. Ask a question on its own (methodology, or how a peer company
reports) or attach a bill first; attaching is optional. While the agent works, the steps
arrive as they happen: the real tool transcript being built, not a progress bar on a
timer. Each answer then folds that working into one collapsible row whose summary names
what was done and, when the audit found anything, how many flags it raised, so a failed
audit is visible even with the row closed. Open it to see every tool call with its
arguments and its result.

For a bill, the answer shows the figure in kg and tonnes, the arithmetic written out, and
the factor with its publisher, both years, source document and page or table, followed by
the disclosures the result must carry. **Those numbers are read from the structured output
of `calculate_emissions`, never parsed out of the agent's prose**: the agent's wording is
shown separately and nothing is extracted from it. When a figure was expected (a document
was attached, or the agent went down the calculation path) and none came back, the row
says so; a plain question carries no such note.

If an audit flags the reply (a number no tool produced, a quote no source contains, "verified
by hand" without a looked-up figure, or a search that found nothing and was not admitted),
a red warning naming each finding sits directly above the reply. The reply is still shown.

### Asking a question about a bill from the shell

```bash
curl -F file=@data/generated/electricity_bill/clean/elec_010.pdf localhost:8000/upload
# {"session_id":"sess_…","document_id":"doc_…", …}

curl -s localhost:8000/chat -H 'content-type: application/json' -d '{
  "message": "What are the Scope 2 emissions for this bill?",
  "session_id": "sess_…"
}'
```

The reply comes back with `figures` — the structured output of each
`calculate_emissions`, with the factor and its provenance — alongside the prose, the tool
transcript that produced it, the turn count, and `unverified_figures`, which must be empty.
`POST /chat/stream` is the same turn as server-sent events, emitting each tool result as it
lands and then exactly one `final` event carrying the whole response.

Sessions are in-memory, so they do not survive a restart; persistence is a Tier 3 concern.

### Database

Any Postgres 15+ will do. Either point `DATABASE_URL` at a hosted instance, or:

```bash
docker compose up -d db
```

Then load the emission factors (safe to re-run — it upserts):

```bash
make seed          # EMA grid emission factors (Scope 2), 20 years
make seed-desnz    # UK DESNZ fuel combustion factors (Scope 1)
```

Both are idempotent: re-running changes nothing. `make verify-desnz` re-reads the DESNZ
workbooks and diffs them against the values the loader carries, so the transcription is
checkable rather than trusted once — it needs the git-ignored spreadsheets present.

### MCP server

The same tools the agent uses are available to any MCP client, over stdio:

```bash
make mcp          # uv run python -m carbon_r.mcp_server
```

For Claude Desktop, add this to `claude_desktop_config.json` (Settings, Developer, Edit Config),
with the absolute path to your checkout and the absolute path to `uv` (`which uv`; Desktop starts
with a minimal PATH, so a bare `uv` may not be found). The server reads `DATABASE_URL`,
`OPENAI_API_KEY` and the model names from the checkout's `.env`, so no key goes in this file.
`DYLD_FALLBACK_LIBRARY_PATH` is for macOS with Homebrew, where WeasyPrint (the report PDF)
needs it; leave it out elsewhere. Quit Desktop fully and reopen it after saving.

```json
{
  "mcpServers": {
    "carbon-r": {
      "command": "/ABSOLUTE/PATH/TO/uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/Carbon-R",
               "python", "-m", "carbon_r.mcp_server"],
      "env": {
        "UV_PROJECT_ENVIRONMENT": ".venv-carbon-r",
        "DYLD_FALLBACK_LIBRARY_PATH": "/opt/homebrew/lib"
      }
    }
  }
}
```

Tried once by hand in Claude Desktop (28 Dec 2026): factor lookup, a refused lookup, methodology
search, an LPG invoice through to a calculation, and a saved report with a drafted
questionnaire. One session, not a measured rate; see `docs/blocks/TIER3_BLOCK4.md`.

The tool list is read from the agent's own registry, so it is always the agent's tools plus one:
`register_document(path)`, which makes a local PDF, PNG or JPEG available to
`extract_from_document`. Every result keeps the `{status, data, message}` envelope, with the
factor, unit, publisher, year, document and page that rule 2 requires.

**What this transport does not give you.** The agent loop checks its own reply: a number that no
tool produced, or a quote that no tool returned, is flagged. Over MCP the reply is written by
the client's model, and nothing here checks it. The server states the rules in its
`instructions`, and every figure it returns was computed in Python, but a client's model can
still do arithmetic of its own. Treat any number that is not copied from a tool result as
unchecked.

### Deploying

`render.yaml` is a Render Blueprint: one Docker web service on Render's free plan, one instance, with
`/health` as the health check. Sessions and the rate limiter are in memory, so it must stay one
instance. The free plan sleeps when idle, wakes slowly on the next request, and loses every
session each time, which is acceptable for a demo and not for a service people rely on. Set `DATABASE_URL`,
`OPENAI_API_KEY`, `OPENAI_MODEL` and `OPENAI_EMBEDDING_MODEL` in the Render dashboard; none of
them is in the file.

The container's entrypoint applies the migrations and loads the factors that are committed (the
EMA and DESNZ factors and the verified peer figures). The data that needs the git-ignored
documents or an OpenAI key is loaded once, from a checkout, against the hosted `DATABASE_URL`:

```bash
make seed-epa embed-epa embed-index ingest-methodology ingest-peer
```

Until that has been run, `search_methodology` and `search_peer_disclosures` say nothing is
ingested, and spend-based Scope 3 has no categories to suggest. Uploaded files are not kept
across a restart, which matches the sessions they belong to.

`POST /chat`, `POST /chat/stream` and `POST /upload` are rate-limited per client
(`RATE_LIMIT_PER_MINUTE`, default 10), and `/chat` and `/chat/stream` share a whole-app daily
cap on model calls (`DAILY_MODEL_CALL_CAP`, default 500). Over a limit the answer is a 429 with
`Retry-After`. The defaults are a guard against spending someone else's API budget, not a
measured capacity.

Tracing is optional: with the `tracing` extra installed (`uv sync --extra tracing`; the Docker
image has it) and `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` set, each agent
run is one Langfuse trace (`run-agent`), with each model call as a generation and each tool call
as a span, typed `retriever` for a lookup or search and `tool` otherwise. Each MCP tool call is
its own trace, grouped by connection. `LANGFUSE_HOST` may also be given as `LANGFUSE_BASE_URL`. `LANGFUSE_ENVIRONMENT` names the deployment and the
release is the package version. Inputs and outputs are not sent unless
`LANGFUSE_CAPTURE_CONTENT=true`.

![One agent run in Langfuse: run-agent, two decide-next-step generations, the emission-factor lookup and the methodology search with its embedding and judge calls](docs/images/langfuse-trace.png)

One run of a local session with content capture on (synthetic question, no customer data): the tree
is the agent run, its model calls and its tool calls. The dollar amounts Langfuse shows come from
its own price table and are not used anywhere in this README; the cost figures here are computed
from OpenAI's published prices ([SOURCES.md](docs/SOURCES.md), row 21).

### Generating documents and scoring them

```bash
make docs-plan    # print the synthgen v1 quirk x tier table and pre-render checks; writes nothing
make docs         # the synthgen v1 set: 198 documents + answer keys (git-ignored)
make eval         # score routing, extraction and the pipeline on v1 (holdout excluded),
                  # per tier and per quirk, with and without the one retry
make eval-holdout # the held-out layout only - scored once, at the end of Block 3
make eval-scenarios      # 21 company-year scenarios at calculation level (0 model calls)
make scenarios           # render those scenarios' 676 documents (git-ignored)
make eval-scenarios-e2e  # three of them end to end, through extraction (model calls)
make eval-block1  # the Block 1 set (36 clean documents), as Block 1 measured it
make agent-smoke  # end-to-end flow check of /upload + /chat on 5 Block 1 bills
make flow-10      # the same flow on 10 Block 1 bills spanning both factor years
make flow-scope1  # one Block 1 document of each kind, including a refusal
make flow-block2  # v1: a bill across 31 Dec 2023, an MWh bill, a balance forward, a photo
make ingest-methodology  # chunk + embed the local GHG Protocol PDFs (idempotent; local only)
make eval-retrieval      # score search_methodology on the dev split (model calls)
make ingest-peer         # chunk + embed the local peer reports (idempotent; local only)
make check        # ruff + the full test suite (855 pass, 1 skipped, with everything local)
```

## Data provenance

No third-party source document is committed to this repo. Emission factors are transcribed
from primary sources with their citation recorded alongside, and every dataset used is
listed in [SOURCES.md](docs/SOURCES.md) with its publisher, URL and retrieval date.

| Factor | Publisher | Licence | Scope | Basis |
|---|---|---|---|---|
| Singapore grid electricity, 2005–2024 | EMA, *Singapore Energy Statistics 2025*, Table 2.4 | — | 2 | CO₂ only |
| LPG, diesel, petrol, 2025–2026 | DESNZ, *GHG Conversion Factors*, sheet `Fuels` | Open Government Licence v3.0 | 1 | CO₂e |
| 1,016 US supply-chain categories, 2022 US dollars | US EPA, *Supply Chain GHG Emission Factors v1.3.0 by NAICS-6* | EPA Data License (public domain) | 3, spend-based | CO₂e |
| 19,723 plain-language index terms mapped to those categories (no factor values) | US Census Bureau, *2017 NAICS Index File* | file read; the Census Bureau's public-use statement read (cite the Census Bureau as the source) ([SOURCES.md](docs/SOURCES.md) §20) | n/a | n/a |

Methodology passages come from the GHG Protocol Corporate Standard (2004), Scope 2 Guidance
(2015) and Scope 3 Standard (2011), WRI / WBCSD. They are used locally under
ghgprotocol.org's Terms of Use, which prohibit public reproduction; their text is never
committed or published. Licences and hashes are in [SOURCES.md](docs/SOURCES.md) and the
`sources` table.

Peer passages come from 12 companies' own sustainability reports (copyright of each
issuer), used locally; only their provenance is committed (`data/peer_sources.json`). A
public deployment would cite them, not display them. The verified peer figures
(`data/peer_disclosures_verified.json`) are facts taken from those reports, each with its
page citation; the reports themselves are not redistributed. The figures are as
self-reported by each company, checked by the author against the cited page on the stated
date, and not independently assured.

The DESNZ factors are **published for the UK, not Singapore**, and every result that uses
one says so. They are also CO₂e where EMA's is CO₂ only, so a figure combining the two
carries a disclosure that the carbon-dioxide-only line excludes methane and nitrous oxide.
The reasoning behind choosing the 100%-mineral diesel and petrol rows — and the fact that
it rests on an **unverified assumption** about Singapore pump fuel — is recorded in
[SOURCES.md](docs/SOURCES.md) §9.

## Limitations

Stated plainly, because they bound what any number here means:

- All documents processed so far are **synthetic**. None are real customer documents.
- Emission estimates produced here are **not assured** by any third party.
- **Peer search returns prose, not figures.** The reports' text layers misread tables, so
  search never states a number. 170 + 53 figures from 13 files have been verified separately
  (see [Verified peer figures](#verified-peer-figures)), as self-reported and not assured;
  the agent states them only through `lookup_peer_disclosure`. Whether drafting misses rows
  has been measured for eight of the eleven reports. Peer retrieval is measured on 30 questions and
  the agent on 8 cases of 3 runs each — small samples, recorded in
  [TIER2_BLOCK4.md](docs/blocks/TIER2_BLOCK4.md).
- **The audits warn, they do not stop.** A reply that states a number no tool produced,
  rewords a quote, says "verified by hand" without a figure looked up in that turn, or
  answers after a search found nothing without saying so is still shown, with a red
  warning above it naming what was found, and the run is logged. On a table-like peer
  passage the agent did all of these (agent cases, above).
- Electricity figures are **location-based** (average grid intensity), not market-based.
- **The fuel factors are not Singapore factors.** LPG, diesel and petrol use UK DESNZ
  values, flagged as non-Singapore on every affected result. That they are the closest
  available is a judgement, not a measurement.
- **Diesel and petrol use the 100%-mineral rows on an unverified assumption** about the
  biofuel content of Singapore pump fuel. NEA's own fuel specification has not been read.
- **Every figure here is one run.** The synthgen v1 numbers cover four layouts, three
  tiers, scans, photos and quirks — but each measure was run once, so run-to-run variation
  is unmeasured. A clean run is weak evidence of correctness, not proof of it.
- **A CO2-only electricity figure is labelled "kg CO2e".** `calculate_emissions` names its
  unit "kg CO2e" whatever the factor's gas basis. Mixing CO2 and CO2e lines is disclosed;
  a figure that is CO2 only is not labelled as such.
- **In synthgen v1, a hard LPG or fuel document is harder to read, not harder to
  interpret**: their injected quirks are all money decoys, and every hard one carries the
  same three, so per-quirk results on them are confounded. See docs/blocks/TIER2_BLOCK2.md.
- **The evals have found defects that the tests did not.** In Block 1 four, in Block 2 a
  defect in the eval itself, in Block 3 a memoised database error and a retry that
  overwrote correct fields. Each is recorded in its block's write-up. A green suite is not
  evidence that a measurement is sound.
- **The LPG documents carry less variation than their count suggests.** Gas is delivered in
  whole cylinders. synthgen v1 adds per-delivery invoices, top-up visits and mixed sizes,
  but a steady account's monthly invoices still often share a kg figure.
- **The classifier's confidence threshold (0.7) was chosen by eye**, with no labelled set of
  ambiguous documents behind it.
- **The interface has no automated interaction coverage.** The page's rendering is tested
  against the shape of the response (and two of its conditions are run in Node); attaching,
  sending and folding the working have been used by hand, not driven by a scripted browser.
- **Sessions and uploads accumulate** with no eviction, and a restart loses every session.
- **The holdout showed the normaliser overfits its layouts.** On layout `d`, every emissions
  figure was right, but 24 field failures came from two printed labels that layouts a–c do
  not use. They are recorded and not fixed, and the holdout can no longer measure a fix
  for them.
- **Company-year figures are Python functions, not yet agent tools.** The roll-up and the
  allocation are measured by the scenario eval; asking the chat for a year's total or an
  allocated figure arrives in Tier 3. Allocation by revenue share is an assumption, and
  is labelled as one.
- **Methodology retrieval is measured on 48 questions**, 6 per cell, written by one person
  from the documents. Its refusals depend on a judging model that is not deterministic, and
  its quote check proves a quote exists in a source, not that it answers the question. A
  public deployment would show citations rather than GHG Protocol passages.
- **Spend-based Scope 3 is indicative, and a person must choose every category.** It multiplies
  money by an American industry average in 2022 dollars, with no adjustment to the spend year, for
  a Singapore business. The first, silent matcher failed a held-out test and was replaced by
  suggest-and-confirm. With five suggestions the right category was among them for 95% of items (52
  of 55) on a fresh 83-item set, and 10 of 12 on the items labelled without the Census index; the
  earlier three-suggestion design passed a different 81-item set by one item (86%). Most items still
  come with a question (49 of 55). One labeller; clean ledger documents in two
  layouts only; a person's choices were not measured.
- Where no factor is published for a document's activity year, the latest factor at or
  before it is used, up to two years back, and the substitution is stated on the result.
  Beyond two years, or where nothing is published at or before that year at all, the tool
  returns `no_results` rather than a stale figure. DESNZ publishes no back series, so an
  activity year before 2025 reaches that path for the fuel factors — one document in the
  set does so on purpose.

## Layout

```
src/carbon_r/
  config.py    settings from the environment
  db.py        connection helper and the migration runner
  sources.py   the source registry: every document read, with licence and sha256
  leak_check.py  where real peer figures may be committed (one file), checked per commit
  peer_sources.py  the peer reports' committed list, and their page offsets
  rag/         retrieval: chunking, embedding, ingestion, the methodology eval key
  main.py      FastAPI app: the page, /health, /upload, /chat, /chat/stream
  money.py     one definition of "round to cents", shared by generator and extraction
  models/      Pydantic domain models: answer keys, extraction targets, activities,
               factor citations, and the document-kind classification
  xlsx.py      a read-only xlsx reader, for transcribing publishers' workbooks
  synthgen/    the synthetic-document generator (answer first, then the document):
               layouts, quirks, degradation, and the company-year scenarios
  tools/       what the agent may call (including methodology.py, peer.py), plus company_year.py —
               a roll-up and an allocation that are Python only, not yet exposed as tools
  agent/       the tool-calling loop, the session workspace, the figure and quote audits
  api/         request and response models, upload storage, the SSE stream
  static/      the page: one HTML file, its stylesheet, its script, and a spring
db/migrations/ schema, applied in filename order
scripts/       factor loading, document and scenario generation, the extraction,
               scenario and retrieval evals, methodology and peer ingest, peer intake, the flow
               checks, the container entrypoint
tests/         in a clean copy (no .env, data or database; what CI runs): 1000 pass, 26 skip - the ones needing a
               database, the workbooks, the corpus or the peer reports. With all of
               those present locally: 1025 pass, 1 skip
docs/          architecture diagram, ADRs, the GHG Protocol skim guide
data/evals/    the retrieval keys (hashes or local anchors, no source text), the agent cases, committed runs
data/peer_sources.json  provenance of the peer reports (the reports are local)
data/peer_disclosures_verified.json  the verified peer figures, with citations and draft values
data/uploads/  documents uploaded at runtime — git-ignored, never committed
data/raw/      source documents and publishers' workbooks — git-ignored, never committed
data/generated/ synthetic documents, answer keys, eval runs — git-ignored
Dockerfile, docker-compose.yml   the image and the two-container stack
.github/workflows/ci.yml         lint, offline tests, image build
```
