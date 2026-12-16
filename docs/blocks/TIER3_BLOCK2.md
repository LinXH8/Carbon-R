# Tier 3 Block 2 — spend-based Scope 3

Written for someone who was not there: the design decisions and their reasons, the defects
found and what caught them, and the evidence behind every number. Environment details and
career notes live in the local build log, not here.

**Status (2026-12-16):** built and measured on the **dev split**. The test split has **not**
been run. The author reviewed the seven labels flagged `REVIEW` on 2026-12-16, after the dev
results had been seen; what changed, and what it did to the dev numbers, is in "The label
review" below. Every number in this record is on the key as reviewed.

## What this block has to do

Estimate Scope 3 from what a business spent ("S$4,200 on tea leaves"), by matching each
purchase to a US EPA supply-chain category and multiplying the spend, in US dollars, by that
category's kg CO2e per dollar. The model chooses a category and reads a page; it never
converts a currency, never fetches a factor value and never adds anything up (CLAUDE.md rules
1 and 3).

## The data

US EPA *Supply Chain Greenhouse Gas Emission Factors v1.3.0 by NAICS-6*: 1,016 rows, all
GHGs as CO2e, in 2022 US dollars at purchaser prices (DOI 10.23719/1531143, released
2024-07-05, EPA Data License). Licence and release were read from EPA's own pages;
`docs/SOURCES.md` row 18 records the file hashes. The loader follows the DESNZ pattern: a
committed literals file (`data/epa_supply_chain_factors_v1_3_0.json`), `--verify` diffs it
against the publisher's CSV, and loading twice inserts nothing the second time.

Two choices a reader should know:

- **The "with margins" column.** It is stated in purchaser prices, which is what an invoice
  is. The other two columns are kept in `notes` so the figure can be re-derived.
- **No adjustment from 2022 dollars to the spend year.** The publisher calls it optional and
  recommended; it needs a commodity price index that has not been sourced. Every result says
  so (`dollar_year_unadjusted`).

## How a purchase becomes a figure

```
description -> embed -> top 10 category names -> judge picks one (or none), with a confidence
            -> Python checks the pick -> exact SQL fetch of the factor for that category
amount + date -> Frankfurter reference rate on that date -> US dollars (Decimal)
calculate_emissions(dollars x factor) -> total, with every input returned
```

- **The factor value never comes from similarity search.** Embeddings choose a *category
  name* (`factor_category_embeddings`, a table apart from `document_chunks`); the value is
  fetched by `(category, unit, year)`.
- **Every way of not knowing is `no_results`: "please categorise this item".** The nearest
  name is below the retrieval floor; the judge chose none; the judge named something that was
  not a candidate (never trusted); or its confidence is below the threshold. The agent then
  says the item is not in the total and asks.
- **`convert_currency` is not model-callable.** `match_spend_item` calls it, so the model
  never passes a US-dollar figure. Frankfurter's response shape was checked by a live call
  (its docs show none). A weekend date gets the previous working day's rate; a rate more than
  7 days from the spend date is refused.
- **Every item is logged** in `spend_items` (migration 0012): the description, the amount, the
  rate and its date, the candidates, the judge's pick, reasoning and confidence, and whether
  it matched or was put back. A write that fails never changes the answer.
- **Allocation to one customer** is `allocate_scope3`, from revenue figures the user states.
  It is an assumption and the result says so.
- **Disclosures** on every spend-based figure: indicative with high uncertainty, a US factor
  (not Singapore), 2022 dollars unadjusted, not assured.

## Purchase ledgers

An uploaded ledger is a fourth readable document kind. It yields **rows, not activities**: a
row has no factor until it has been categorised, and categorising may put it back. So the
reading returns the rows and `extract_from_document` tells the agent to call
`match_spend_item` once per row and `calculate_emissions` once over the matched rows. Two
decoys are deliberate and are not purchases: the per-currency total at the foot, and month
headings (layout B). The page's own totals are read, and `check_consistency_ledger` compares
them with the sum of the rows Python typed, which is how a skipped or invented row shows up.

## The answer keys, and rule 4

- **Matching:** `data/evals/spend_items.json`, 54 invented purchases for a restaurant kitchen.
  The author labelled each one with a 6-digit NAICS code from the EPA file's titles, or `NONE`
  where the description cannot be categorised, with optional alternates. Nothing was
  suggested to the author; the worksheet was blank (`scripts/make_spend_worksheet.py`). The
  split is a seeded shuffle: 27 dev, 27 test. 8 items are `NONE` (4 dev, 4 test). Seven labels
  were flagged `REVIEW` and then reviewed by the author (below).
- **Ledgers:** produced by the generator from those 54 items (`synthgen/ledger.py`), six
  ledgers of nine rows, never mixing splits, alternating two layouts. The generator writes no
  category.
- **The Scope 3 total:** the earlier checklist target ("about 148 t") was dropped. A total
  copied from a planning figure is not a key; the eval computes the expected total itself
  (below), as the synthgen spec requires for every expected figure.

## The thresholds, and how they were chosen

The values were chosen from the dev results by applying one principle, that a wrong figure is
worse than an item put back: **no wrong match on dev first**, **then the most exact matches**.
The principle was applied after the sweep had been read, not recorded before it, so the order
cannot be checked from the repository; the test split was not used. The 27 dev items are 23 the author could categorise and 4 labelled `NONE` (vague). "Put back"
is counted within each group: for the 23 it is a miss (the tool could have matched the item
and did not), for the 4 it is the correct answer. At the frozen setting that is 8 misses and
4 correct, 12 items put back in all. The dev split, on the reviewed key
(`spend_dev_20261216T100025Z` for top 10, `spend_dev_20261216T100059Z` for top 5):

| Setting | Exact | Wrong | Put back | The 4 vague items |
|---|---|---|---|---|
| top 5, confidence 0.75 (the provisional values) | 12 of 23 | 2 | 9 | 3 put back, 1 wrongly matched |
| top 10, confidence 0.75 | 15 of 23 | 2 | 6 | 3 put back, 1 wrongly matched |
| **top 10, confidence 0.90 (frozen)** | **15 of 23** | **0** | 8 | **4 of 4 put back** |

Counting a vague item that gets matched as a wrong match, 0.90 is the only setting with none.
The thresholds were frozen on the key as it stood before the review (see "The label review");
the principle gives the same choice on the reviewed key. Runs before the review, kept as the
record of that choice: `spend_dev_20261216T064457Z` (top 5) and `spend_dev_20261216T071217Z`
(top 10), both scored against the earlier key (different `key_sha256`). Two duplicate runs of
the top-10 setting were deleted. All runs were on an uncommitted tree.

- **Retrieval was the bottleneck, not the judge.** The author's label was among the top 5
  candidates for 14 of 23 items and among the top 10 for 19 (acceptable alternates: 16 and
  21). Of the 19 where the label was shown, the judge picked it for 16 (top 10). Hence
  `TOP_K` 5 to 10.
- **Confidence 0.90 removed every bad match.** They were "fresh fish fillets" (retail fish,
  confidence 0.86 at top 10; 0.96 at top 5, which no threshold removes), "website design"
  (0.87) and, since the review made it a vague item, "social media advertising" (0.81). The
  lowest-confidence correct match kept is 0.91. That is a margin of 0.04 on 27 items, so 0.90
  is a cautious choice and not a precise optimum.
- **The retrieval floor (0.30) did nothing on dev.** The lowest best-similarity of any dev
  item is 0.309. It is a guard against nonsense input and was not tuned.
- The thresholds are frozen in `tools/factor_match.py` (`THRESHOLDS_FROZEN = True`).
  `eval_spend.py --split test` refuses to run while they are provisional.

## Evidence (dev split)

Matching, at the frozen thresholds (`spend_dev_20261216T100025Z.json`): **15 of 23**
categorisable items matched the author's code exactly, **0** matched anything else, **8** were
put back (misses); **4 of 4** items the author could not categorise were put back (correct),
none matched. 15 + 0 + 8 + 4 = 27.

Ledgers (`ledger_dev_20261216T100150Z.json`), 3 ledgers, 27 rows, both layouts:

| Measure | Result |
|---|---|
| Classified as a ledger | 3 of 3 |
| Rows found, by printed reference | 27 of 27 |
| Rows with every field exact (reference, date, description, currency, amount) | 27 of 27 |
| Rows read that the page does not hold (a total, a heading) | 0 |
| Page totals equal to the key's | 3 of 3 |
| Retries triggered | 0 |
| Categorising the rows read | the same 15 exact, 0 wrong, 8 put back; 4 of 4 vague put back |
| Chain total, from 15 matched rows | 14,121.93 kg CO2e |
| `T_key`: every categorisable item at its label | 19,900.94 kg CO2e |
| Gap | -5,779.01 kg CO2e, **all** from the 8 put-back categorisable items (listed per item in the run) |
| Tool total equal to its recomputation from its own returned inputs | yes |

`T_key` is computed in the eval in plain Python from the hand labels, each label's exact-SQL
factor and the same recorded Frankfurter rate. The gap is what the tool declined to estimate,
not an error. Reading the page was not the limiting step on this set.

**A flow check, not a measurement:** the real agent, given an uploaded dev ledger, called
`extract_from_document`, then `match_spend_item` once per row (9), then `calculate_emissions`
once over the 6 matched rows, in 4 turns, and listed the 3 put-back items as not in the total.
Every required disclosure was present and the audits flagged nothing. One run.

## The label review

The author reviewed the seven labels flagged `REVIEW` on 2026-12-16 and changed the worksheet,
re-exported with `make spend-key`. What changed:

| Item | Split | Change |
|---|---|---|
| 020 fresh noodles | test | dry pasta alternate removed |
| 030 kitchen cleaning chemicals | test | note only |
| 032 accounting services | test | main and alternate swapped (certified firm as main) |
| 033 uniform laundry | test | rental categories removed as alternates |
| 038 social media advertising | **dev** | now `NONE` (too vague: agency or platform?) |
| 046 staff uniforms | **dev** | note only; all three codes still accepted |
| 048 gas range | test | now `NONE` (commercial or household?) |

Two of the seven are dev items, and the review came **after** the dev results had been read.
Only 038 changes a dev score: the judge had matched it to the agency category at confidence
0.81, which counted as exact and now counts as a vague item matched. At the frozen threshold it
is put back either way (so it is correct now and was a miss before), and it makes the looser
settings look worse, not 0.90. A reader should weigh that: the review was the author's own
reading, recorded in the worksheet notes, but its timing means dev is not a clean held-out
number for that item. The test split's labels were changed before any test result existed.

## Defects found, and what caught them

- **Retrieval, not judging, limited accuracy** (14 of 23 in the top 5). Found by storing raw
  candidates and judgements and sweeping offline; fixed by a wider candidate list.
- **A confident wrong match that no threshold removes** (fish fillets at 0.96 with 5
  candidates). The judge's confidence is not calibrated. Recorded as a limit.
- **My own literals collided with real peer figures** (a few short decimals used as test and threshold values), caught
  by the leak check and changed. Six values in the EPA literals equal peer figures by chance
  and were reviewed by the author into `data/leak_check_coincidences.json`.
- **A ledger reading would have said "no measurable activity, ask the user".** That is the
  honest message for a bill and a wrong one for a ledger. Caught on reading the extractor's
  message path; the tool now counts rows and tells the agent the next step.
- **The classifier prompt changed, so the extraction pipeline hash changed.** Every cached
  extraction reading for the three older kinds is invalidated. Their recorded results stand
  as measured at their commits, but have not been re-run on this pipeline.

## What is open

1. **The test split is unrun.** The labels are now reviewed, so it can be run, once.
2. **27 dev items, one labeller.** The frozen thresholds are cautious, not optimal. The
   ledger eval re-uses the same 54 items, so it does not add independent matching evidence; it
   adds the reading and the total.
3. **Clean ledgers only**: two layouts, no holdout layout, no scanned or photographed tier.
4. **The runs recorded here were on an uncommitted working tree** (marked in the run files).
5. **The three older document kinds and the peer agent cases have not been re-run** since the
   classifier and system prompt grew. Nothing in the README about them is re-measured.
6. **Frankfurter's source terms (the ECB's) are unread.** SOURCES row 19 says service docs
   read, source terms not.
7. **Factors are US, 2022 dollars, unadjusted**, and a Singapore business's supplier mix is
   not an American one. The figures are indicative.
