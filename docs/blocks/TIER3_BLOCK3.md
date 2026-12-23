# Tier 3 Block 3: saved reports, a carbon-tax threshold note, questionnaire drafting

Status: built 21 Dec 2026. The calculation-level eval is described below with its criteria,
written before the first run; the result section is filled in after it.

## What this block has to do

Until now a figure existed only in a session's memory. A user could not keep, send or later
check a report in which each line names its source, and a customer's supplier questionnaire
had to be answered by hand. This block adds three things, each feeding the next:

1. **A saved report** (`reports`, `report_items`, migration 0014). One row per report, one row
   per calculation line, each line a snapshot of the calculation (the quantity, the document
   and page it was read from, the factor with publisher, year, source document and page).
2. **A supplier summary and PDF**, rendered from the saved report, never from the reply.
3. **Questionnaire answers** drafted from the report, with every figure inserted by code.

A short carbon-tax note rides along on the report (below).

## How a figure gets into a report

```
extract_from_document -> lookup_emission_factor -> calculate_emissions   (calc_N, in memory)
        build_report  ->  tools/report.py: sum, per scope, snapshot lines   (Python)
                      ->  report_log.save_report: reports + report_items     (database)
                      ->  report_pdf.render_pdf: the PDF                     (from the report)
        draft_questionnaire -> tools/questionnaire.py: fixed question set, templated answers
```

`build_report` takes labels only (company, period). The model passes no figure, and the tool
refuses an argument it does not define. Totals are summed from each line's exact product, as
`calculate_emissions` does, so a total cannot disagree with its lines in the last place.

## Decisions

- **Reports are saved on request, as a snapshot.** Not every calculation is persisted. Each
  `report_items` row keeps the activity and factor as the user was shown them, and also holds
  a foreign key to the `emission_factors` row it used, so a line cannot cite a factor that is
  not in the table. A failed write does not stop the answer: the report and PDF still return,
  and the page says the report was not saved.
- **No reopening later.** The app has no user accounts, so a saved report is an audit record
  and the user keeps the PDF. Reopening by link would need an access decision.
- **A line's page is 1.** An uploaded document is read as one page (`extract_from_document`),
  so a line read from a document cites that document and page 1. A spend row read from an
  uploaded purchase ledger cites that ledger and page 1 too: `match_spend_item` takes the
  ledger's `document_id` (refused unless it is a purchase ledger read in this session) and the
  session keeps it by activity handle. A spend the user typed in the chat has no document;
  its source is its `spend_items` row (`spend_item_id`) alone, and the PDF says so.
- **The questionnaire is templated by code, not drafted by the model.** The plan allowed the
  model to write the surrounding words. It does not: every answer is built in
  `tools/questionnaire.py`, so no figure and no claim in a draft was typed by the model
  (rule 1). The model chooses the tool and relays the result. The cost is stiffer wording.
- **A question the report cannot answer is `needs_input`**, with the reason. No Scope 1 lines
  is not zero Scope 1 emissions, and a reduction target or assurance the company arranged
  itself is the company's to state.
- **Peer examples** are verified `lookup_peer_disclosure` figures from the session, quoted as
  printed with their citation and caveat. Nothing is summed, converted or ranked. With none
  looked up, the peer question is `needs_input`.
- **The existing audit already covers the drafts.** Report and questionnaire payloads are
  recorded like any tool result, so a reply that repeats a draft's figure passes and an
  invented one is flagged (tested in `tests/test_questionnaire.py`). No audit code changed.

## The carbon-tax note

Read from the Carbon Pricing Act 2018 (SOURCES.md section 5, re-read 21 Dec 2026): the tax is
charged on **direct emissions** of facilities at or above **25,000 tCO2e a year**, at **S$45
per tCO2e** for 2026. So the note tests Scope 1 against the threshold, and for a small
business says it is far below and the tax does not apply on these figures. Scope 2 is not
taxed under the Act; the checklist's earlier example, "Scope 2 tonnes x S$45", was wrong and is
corrected there. A cost figure appears only if the threshold is reached, and is labelled
indicative: the threshold is tested per facility, and a company total can span several. The 5%
offset cap is read in Regulation 9 of the Carbon Pricing (Carbon Tax, Carbon Credits and
Registries) Regulations 2020 (SOURCES.md section 5, 23 Dec 2026), but it matters only to a
facility that pays the tax, so the note does not mention it.

## Not done

- Climatiq fallback: a request-time factor fetch, forbidden by rule 3.
- SP Group tariffs: not verified from a primary source.
- Reopening a saved report in the app (no accounts).

## The eval, and its criteria (written before the first run)

`scripts/eval_report.py` runs every one of the 21 company-year scenarios through the real
path with **0 model calls**: the generator's truth activities, exact-SQL factor lookup,
`calculate_emissions`, then `build_report` and `draft_questionnaire`. Only activities in the
scenario's reporting year, and with a published factor, enter the report, as a user's report
would hold only what the agent could calculate. The key is the generator's, and the expected
totals are computed a second way, in exact rationals (the same route `eval_scenarios.py` uses),
so the report builder is not checked against itself.

Each scenario is scored on these checks, and the block passes if **every check holds in all
21 scenarios**. Nothing is tuned afterwards; a failure stays recorded.

| Check | Holds when |
|---|---|
| `total_exact` | the report total equals the rational total of Scope 1 + Scope 2, rounded half up to the grams `calculate_emissions` keeps |
| `scope_split_exact` | each present scope equals its expected figure; an absent scope has no entry (never 0) |
| `total_is_sum_of_lines` | the total equals the sum of the lines' exact products |
| `lines_cited` | every line carries publisher, year used, factor unit, source document, source URL and factor page, and the document name and page 1 |
| `questionnaire_figures` | the Scope 1 and 2 answers contain the expected kg figure for a present scope, and are `needs_input` with no figure for an absent one |
| `questionnaire_open_items` | target and assurance are `needs_input` in every draft |
| `questionnaire_audit` | every number in the drafted answers passes `audit_figures` against the payloads |
| `tax_note_exact` | `reaches_threshold` equals the exact test of Scope 1 tonnes against 25,000, and no cost appears below it |

What this does **not** measure: model behaviour (whether the agent calls `build_report` at
the right time and relays the draft faithfully), extraction accuracy, or how useful a customer
finds the answers. The agent flow is checked by hand in the section below.

## The spend-line eval, and its criteria (added 23 Dec 2026, written before its first run)

The 21 scenarios above hold no spend lines, so the first result says nothing about Scope 3.
`scripts/eval_report.py` gains a second part over the 24 synthetic purchase ledgers built from
the hand-labelled spend key (216 rows, 171 of them categorisable). 0 model calls: each row is
confirmed at the key's category (the model's suggestion step is not under test here, and is
measured by `eval_ledger_total.py`), then goes through the real toolkit path: `match_spend_item`
(exact-SQL factor, currency conversion in Python), `calculate_emissions`, `build_report`,
`draft_questionnaire`. The rows come from the generator's truth, not from reading a PDF.
The agent is simulated at its worst: `match_spend_item` is called **without `document_id`**, so
the report can only cite the ledger if the code supplies it.

The expected total is computed a second way, in exact rationals: amount x exchange rate x
factor for each categorisable row, summed and rounded half up to the grams `calculate_emissions`
keeps. The exchange rate is read through `convert_currency` (from the recorded Frankfurter
response, cached), so the rate is shared between the two routes; the multiplication, summing
and rounding are not.

The block's spend part passes if **every check holds in all 24 ledgers**. A ledger with no
categorisable row would have no total to check and is reported as skipped, not passed.

| Check | Holds when |
|---|---|
| `spend_total_exact` | the report total equals the rational total of the ledger's categorisable rows |
| `spend_scope_exact` | the report has Scope 3 only, equal to that total; no Scope 1 or 2 entry |
| `spend_total_is_sum_of_lines` | the total equals the sum of the lines' exact products |
| `spend_line_per_row` | one line per categorisable row: none dropped, none duplicated |
| `spend_lines_cite_ledger` | every line names the ledger's id, its filename and page 1, has a `spend_item_id`, and carries publisher, year, unit, source document and URL for its factor |
| `spend_log_told_ledger` | the spend log was handed the ledger's id and filename for every row |
| `spend_questionnaire` | the Scope 3 answer is `answered`, holds the expected kg figure and says it is indicative; Scope 1 and 2 are `needs_input` with no figure |

What this does **not** measure: whether the matcher suggests the right category (the user
confirms it here at the key's own label), reading a ledger from its PDF, or whether the real
agent passes `document_id` (the eval leaves it out on purpose, to test the code's guard).

**Change after the first run, 23 Dec 2026 (a display change, not a tuning of the checks).** The
questionnaire answers now print kg figures with thousands separators ("2,523.915", where they
printed "2523.915") so they read like the report block. The two checks that look for the
expected figure in an answer (`questionnaire_figures`, `spend_questionnaire`) compare the grouped
form; the digits and the rule are unchanged, and no check was loosened.

## Result

Run `20261221T094508+0000` (`data/generated/eval_runs_TIER3_BLOCK3_REPORT/`, git-ignored),
0 model calls, 21 scenarios, seed 20261020. **Every check held in every scenario: each of the
8 checks 21 of 21, and all 8 together 21 of 21.** The largest report was 48 lines (the mixed-fuel
scenario); the smallest 12 (a year with Scope 2 only).

Limits of that result:

- **The first run was not a clean-tree measurement.** The code and this document were
  uncommitted when the eval ran, so git could not show the criteria were written before it. The
  run file records the dirty tree. The block was then committed (`f0f2622`) and the eval re-run
  on the clean tree (`20261223T073039+0000`): the same result, every check 21 of 21 for the
  scenarios and 23 of 23 scored ledgers for the spend part. The criteria were not changed
  between the runs.
- **The tax note's above-threshold branch is not exercised.** The largest Scope 1 total in the
  set is far below 25,000 t, so the eval only checks "does not apply". The other branch is
  covered by unit tests (`tests/test_report.py`).
- **`questionnaire_audit` is close to tautological.** It audits the draft's numbers against a
  payload that contains the draft itself, so it can hardly fail. It was in the criteria written
  before the run and is reported as run, not edited afterwards. The figures' accuracy rests on
  `total_exact`, `scope_split_exact` and `questionnaire_figures`, which compare with the
  independent rational route. A sharper check (draft numbers against the report payload alone)
  would need the per-scope tonnes the draft derives to be in that payload; not done.
- **Scope 3 is not in the eval.** The scenarios hold no spend-based lines, so the Scope 3 answer
  is checked only by unit tests (`tests/test_questionnaire.py`).
- **Not a model measurement.** Whether the agent calls `build_report` at the right time and
  relays the draft without rewording a figure was not measured. The prompt tells it to, and the
  figure audit would flag a reworded or invented number, but that is not a rate.

### Spend-based Scope 3 result (run `20261223T065659+0000`, 0 model calls, 0 live rate fetches)

Against the criteria in "The spend-line eval" above, unchanged since before the run: **every one
of the 7 checks held in 23 of 23 scored ledgers.** `ledger_024` (split `final`) has no
categorisable row, so it has no total to check and was skipped, as the criteria said; the
script's per-check lines print "23 of 24" because they count it in the denominator. The tree was
dirty, as for the first part.

- **The checks can fail.** With `Toolkit._ledger_of_row` replaced by "use whatever
  `document_id` was passed" (the guard off, the agent passing none), `ledger_001` kept the five
  arithmetic checks and failed `spend_lines_cite_ledger` and `spend_log_told_ledger`. That one
  ledger was checked, by a throwaway patch, and the patch is not kept as a test.
- **The guard is what carries the citation here.** The eval passes no `document_id` on purpose.
  Whether the real agent passes it is unmeasured; with the guard, a missing argument no longer
  loses the ledger.
- **Limits.** The category is the key's label, confirmed as a user would, so the matcher is not
  measured (`eval_ledger_total.py` does that). The exchange rate is shared by both routes. Rows
  come from the generator's truth, not from reading a PDF. The mixed case, a report with Scope
  1, 2 and 3 lines together, is covered by unit tests only.

Tests at this point: 1,345 passed, 1 skipped; lint clean; the leak check reports 0 new. Migrations
0014 and 0015 were each applied to the project database twice with no change on the second run, the
database round trip (`tests/test_report_db.py`) writes a report and removes it, and the
row-level-security lock test covers both new tables.

## Defects found, and what caught them

- **A line cannot say which document it came from.** `calculate_emissions` records its
  documents as a sorted set, not one per line, so a two-document calculation cannot say which
  document a line came from. Found while reading the payload before writing the builder; the
  builder maps each line to its document through its activity handle instead.
- **My first tests assumed the wrong precision.** They expected two decimal places, but
  `calculate_emissions` keeps grams (three); the builder had copied the wrong constants.
  Caught by `tests/test_report.py`; the builder now imports the calculation's own places.
- **Two existing tests listed the tools and the response keys** and had to be extended. That is
  the tests doing their job, not a defect.

- **A ledger row lost its ledger.** Spend activities carry the placeholder source
  `spend_item`, and `build_report` skipped it, so a row read from an uploaded ledger printed
  as "not an uploaded document". Found by the user asking where a spend line's document went;
  none of the 21 eval scenarios has spend lines, so no check could see it. Fixed as above, with
  tests in `tests/test_report_tool.py`. Migration 0015 then added nullable `document_id` and
  `document_name` to `spend_items`, so the audit log records the ledger too (null for a spend
  typed in the chat, and for rows logged earlier); applied twice with no change on the second
  run. The eval still does not cover spend lines.

## One agent run, end to end (23 Dec 2026)

`scripts/flow_report.py`: three Makan Mates 2025 documents (`elec_001`, `lpg_001`, `fuel_001`)
uploaded to one session, one request ("calculate, build a report for Makan Mates Pte Ltd, draft
the questionnaire answers"), the real model through the app's own routes. **One run, three
documents: it says what happened once, not how often.** Not an accuracy measurement.

- The agent called the tools in the order the job needs (3 extractions, 3 factor lookups,
  `calculate_emissions`, `build_report`, `draft_questionnaire`) and stopped in 6 turns.
- The report total, 5,654.289 kg, equals the total the answer keys imply, to the gram; `unverified_figures` was empty; the report was saved, the PDF route returned 200, and the check's own
  rows were removed afterwards.
- The reply relayed the totals, the tax note, the disclosures and the questionnaire status
  without a figure the tools did not produce.
- Two earlier attempts of the same script crashed after the agent had finished, on a bug in the
  script (it read lines the page data does not carry); each left a saved test report, removed
  by hand, and the script now keeps the raw answer first and deletes its report on exit.

What looking at the page and the PDF showed, and what was done about it the same day:

- **The disclosure sentences appeared on the page three times in a row** (the figure card, the
  report block, the questionnaire block), and again in the model's reply. Now a block shows
  them only if none above it does (`renderAnswer`), and the report block leaves out a total the
  figure above already shows and a tax note the questionnaire answers. Tested by running the
  page's own renderer in Node (`tests/test_static_ui.py`), and checked to fail when the rule is
  removed.
- **The method answer printed internal category ids** (`fuel_diesel`) in text meant for a
  customer. Now a name ("diesel", "LPG", "Singapore grid electricity"; a spend category takes
  the title its notes begin with), from one function used by the answers and the PDF.
- **The PDF repeated part of the factor source** (the table name twice, and "sheet 'Fuels';
  sheet 'Fuels', row 35"). Now each is said once (`join_source`).
- **Figures had no thousands separators** in the questionnaire answers and the PDF totals, and
  the questionnaire's wording was long. Both tightened; the digits are unchanged (see the note
  on the eval above).
- **The reply after `build_report` and `draft_questionnaire`** used to restate the report, the
  tax note and every answer. The prompt now asks for two sentences there. A second agent run
  (same three documents) gave exactly that for the report and the questionnaire, with the same
  total, 5,654.289 kg, matching the key. One run, so a look and not a rate.
- **The model's own prose can repeat the page whatever it is told.** The prompt change above is
  a request; it cannot guarantee anything. So the page enforces it: a sentence is printed once
  per turn, wherever it first appears (blocks filter against what the ones above printed, which
  also keeps a disclosure that only the report carries, since a report pools several
  calculations), and when figures, a report or answers are on the page the reply is kept but
  folded away ("The agent's written reply"). It stays open when it asks the user something (it
  contains a question mark) or carries an audit warning, because folding either would hide it.
  The general prompt rule "always state the disclosures" is unchanged, so the reply text and the
  API still carry them. Tested in Node, and checked to fail when the rule is removed.
- **The report's period is typed by the model.** `build_report` takes `period_start` and
  `period_end` as labels; here the agent chose 2025-01-01 to 2025-01-31 (the documents' month),
  and nothing checks it against the activity dates. Not changed.

## Open items

- Reopening a saved report needs an access model.
- The questionnaire is generic; a real customer's form would need its own question mapping.
