# Tier 3 Block 2 — spend-based Scope 3

Written for someone who was not there: the design decisions and their reasons, the defects
found and what caught them, and the evidence behind every number. Environment details and
career notes live in the local build log, not here.

**Status (2026-12-17):** the matcher was redesigned after the held-out failure below (suggest, ask,
confirm, with the Census index) and the redesign met its pre-registered criteria on a fresh final
set, narrowly: see "Evidence (final set)". The earlier status text follows. Built, and measured on
four splits. The thresholds were chosen on dev,
the first test split showed a drop, a retune on the pooled dev and test items kept the same
values, and a **fresh held-out set of 81 items, run once, shows the category matching is not
good enough**: see "Evidence (held-out split)". The ledger reading is solid; the matching is not.
Nothing was changed after seeing the held-out result.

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

## The item sets, and how each was used

216 invented purchases for a restaurant kitchen (`data/evals/spend_items.json`), all hand-labelled by
the author from the EPA file's category titles. A label is a 6-digit NAICS code or `NONE` (the
description cannot be categorised), with optional accepted alternates; nothing was suggested to the
author and none came from model output (rule 4). Amounts, currencies and dates are generator inputs
from seeded random draws, not labels.

| Split | Items | Categorisable / vague | Labelled | Used for | Run file(s) |
|---|---|---|---|---|---|
| `dev` | 27 | 23 / 4 | 2026-12-16 | Choosing the first matcher's thresholds | `spend_dev_20261216T100025Z` |
| `test` | 27 | 23 / 4 | 2026-12-16 | First matcher, run once: 10 of 23 exact (dev: 15). Then counted as seen | `spend_test_20261216T103254Z` |
| `holdout` | 81 | 66 / 15 | 2026-12-16, after the test result | First matcher on unseen items, run once: 29 of 66 exact, 8 confident errors, failed its adequacy check. Then counted as seen | `spend_holdout_20261216T173316Z` |
| `final` | 81 | 59 / 22 | 2026-12-17 | The redesigned matcher, run once: M1 86%, M3 22 of 22 | `suggest_final_20261217T082626Z` |
| **Total** | **216** | **171 / 45** | | | |

Groups of splits:

- **`pool`** = dev + test (54 items: 46 / 8). The retune of the first matcher swept confidence on it
  (`spend_pool_20261216T112940Z`) and kept 0.90. Results on it are tuning results.
- **`seen`** = dev + test + holdout (135 items: 112 / 23). Everything the redesign was built and tuned
  on, including the choice between two judge prompts (`suggest_seen_20261217T072304Z`, the frozen
  prompt; `suggest_seen_20261217T073647Z`, the rejected one).
- **`final`** was never used to build or choose anything. It was run once on the frozen design
  (`724c271`, clean tree). The eval refuses the split until `SUGGESTION_DESIGN_FROZEN` is True.

How the sets came about, in order, and why each was needed:

1. `dev` and `test` were a seeded shuffle of the first 54 purchases (seed 20261216), so the split could
   not be steered by how a model did on an item.
2. The first test result was lower than dev, so `test` could no longer be held out. The author chose
   a larger held-out set: `holdout`, 81 new purchases written before any model saw them.
3. `holdout` exposed the first matcher's failure and was then spent. The redesign needed a set nothing
   had touched: `final`, 81 more new purchases, with `label_source` recorded per item.
4. Each time a set was spent it joined the development data, and a new unseen one was made. The gate
   that enforces this is in code (`factor_match.split_gate` for the first matcher, and the frozen flag
   for the redesign).

Label provenance and review:

- **`label_source`** (Census index lookup, or the author's own reading) is recorded for the `final`
  set only: 44 from the index and 37 their own (22 of those `NONE`). For the earlier sets the nearest
  record is whether the author's note cites the index (11 of 112 categorisable seen items).
- The author reviewed seven flagged labels on 2026-12-16, after the dev results had been seen; this
  changed the label of one dev item and one test item to `NONE` (see "The label review"). `labelled_on` is recorded per item for the
  `holdout` and `final` rows, from each worksheet's save date.

Ledger documents: 15 synthetic ledger PDFs (9 rows each, two layouts) exist for the 135 seen items,
generated from the key (`synthgen/ledger.py`). None were generated for `final`. Ledger runs measured
row reading and the first matcher's total only: `ledger_dev_20261216T100150Z`,
`ledger_test_20261216T103421Z`, `ledger_holdout_20261216T173747Z`.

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

## Evidence (test split, run once at the frozen thresholds)

Run once, after the commit, with no setting changed (`spend_test_20261216T103254Z.json`,
`ledger_test_20261216T103421Z.json`, commit `800ad1d`, clean tree). 27 items: 23 categorisable
and 4 vague.

| | Dev | Test |
|---|---|---|
| Exact match, of 23 categorisable | 15 | **10** |
| Acceptable (an alternate the author accepts) | 0 | 1 |
| Wrong | 0 | **1** |
| Put back (misses) | 8 | **11** |
| Vague items put back (correct), of 4 | 4 | 4 |
| Author's label among the 10 candidates | 19 | 21 |
| Judge picked the label or an alternate, before any threshold | 18 | 17 |

- **The drop comes from the confidence threshold, not retrieval.** The label was among the
  candidates more often than on dev (21 of 23). The judge's pick was a correct category for 17
  of 23 before any threshold. Of the 11 items put back, **6** were correct picks at confidence
  0.78 to 0.88 that 0.90 held back (bean sprouts, white sugar, paper cups, kitchen cleaning
  chemicals, legal fees, business insurance), and **5** were wrong picks that 0.90 rightly stopped
  (pork belly, beer kegs, fresh noodles, hamburger buns, walk-in cold-room repair). So 0.90
  prevented 5 wrong matches on test and cost 6 right ones.
- **The one wrong match** was "uniform laundry service", matched to the linen and uniform supply
  category at confidence exactly 0.90, which the threshold lets through. After the review the
  author accepts only the owned-uniform code for it. Its factor equals the labelled code's, so
  the total is unaffected.
- **0.90 was chosen on 27 items and the test shows what that cost.** On dev, no wrong match was
  worth 8 put-back items; on test, it is 11. The judge's confidence is not well enough
  calibrated to separate right from wrong picks cleanly at any single threshold. The thresholds
  were **not** re-tuned on test (that would use the test split to choose). A fair retuning needs
  more labelled items, with a new held-out set.

Ledgers, test (3 ledgers, 27 rows, both layouts): all 3 classified, **27 of 27 rows exact**, 0
extra rows, page totals 3 of 3. The chain total was **7,489.29 kg CO2e** from 12 matched rows,
against **17,336.96** at the author's labels; the gap of **9,847.67 kg** is the 11 categorisable
items put back, and the tool's total equals its recomputation. The accounting-services row
(acceptable) and the uniform-laundry row (wrong) used a factor equal to the labelled one, so
neither moves the total.

## Retune plan, and a larger held-out set

The test result changes what the evidence can be used for, so the plan is recorded here before
any of it is done.

- **The first test split is spent.** Its results were seen, so it can no longer be held out.
  Dev and test now form the **tuning pool** (54 items: 46 categorisable, 8 vague). Any
  threshold chosen on the pool is a tuning result and is reported as one.
- **A fresh held-out set of 81 items** (`make_holdout_worksheet.py`, ids `spend_055` to
  `spend_135`, split `holdout`) is labelled by the author after the test result existed, and
  recorded per item (`labelled_on`). The descriptions were written before any model saw them and
  were not filtered by model behaviour. Nothing is tuned on it.
- **The gate is in code, not in this document.** `factor_match.TUNED_ON` lists the splits the
  thresholds were chosen on (now `dev`). `eval_spend.py --split holdout` and
  `eval_ledgers.py --split holdout` refuse to run until the pool has been tuned and frozen
  (`TUNED_ON` includes `dev` and `test`), and refuse again if the holdout was ever used to
  choose anything. `--split pool` runs dev and test together and prints the sweep.
- **Order of work:** (1) the author labels the held-out worksheet; (2) the selection rule for the
  pool is written into this file and committed **before** the pool sweep is run, which is
  what the first selection lacked; (3) the sweep on the pool, then freeze; (4) the holdout is
  run once, for matching and for the ledger total, and reported whatever it shows.
- **What a retune can and cannot fix.** On test, retrieval was not the problem (the label was
  a candidate for 21 of 23). The judge's confidence does not separate right picks from wrong
  ones cleanly: 6 correct picks sat at 0.78 to 0.88 and 5 wrong ones at 0.55 to 0.83. A
  different threshold moves items between "put back" and "wrong"; it cannot remove both. If the
  pool shows no setting that keeps wrong matches low without putting most items back, the
  honest conclusion is that confidence alone is not a good enough gate.

## Redesign: suggest, ask, confirm (decided 2026-12-17; criteria fixed before building the eval)

The held-out result showed that the judge's confidence cannot gate a silent match. The author chose
to stop matching silently. The design:

- **No category enters a total unless the user confirmed it.** `match_spend_item` returns up to 3
  ranked suggestions, the best pre-selected, each with the reason. The user accepts or changes; only
  then does a second call (with the confirmed category) fetch the factor and store the handles. The
  confirmed category must be one that was offered for that item in the session (the agent cannot
  invent one), and the audit log records that a person confirmed it.
- **Retrieval searches the Census NAICS index as well as the titles.** Each of the roughly 20,000
  plain-language terms ("ketchup", "chopsticks") points to a NAICS code; the search scores a
  category by its best-matching title or term and shows which term matched. Only codes in the EPA
  file are kept. The Census file is a primary source and is read and recorded before it is used
  (rule 5).
- **The judge is asked what would settle it.** Besides ranking, it says, when two or more candidates
  fit, the one fact that would choose between them ("commercial or household?"), and the tool puts
  that question to the user. A description that fits nothing gets no default.
- **The model still never converts a currency or fetches a factor value.** Confirmation changes who
  decides the category, not who does the arithmetic.

**Caveat, to be stated with every result:** the author's labels for some items came from the same
index the matcher now searches. Items labelled that way are easier than their label alone shows. The
fresh final set records where each label came from (`label_source`: `index` or `own`), and results
are reported for both groups; the `own` group is the fair test. For the 135 items already seen, the
nearest record is whether the author's note cites the index (11 of the 112 categorisable items).

**Baselines, on the 135 items already seen (112 categorisable), titles-only search:** an accepted
code is the top retrieval result for 43%, within the top 3 for 64%, the top 5 for 76%, the top 10
for 89%; the judge's single pick was an accepted code for 71%.

**What is measured on the final set** (81 new purchases, labelled by the author, run once, after
the design is frozen and committed; built and tuned on the 135 seen items only):

- **M1, suggestion coverage:** the share of categorisable items with an accepted code among the 3
  suggestions shown. **Success needs 85% or more.**
- **M2, default correct:** the share where the pre-selected first suggestion is an accepted code.
  Reported; 75% or more is the bar for calling the default good.
- **M3, vague items:** the share of `NONE` items where the tool asks what it needs to know and shows
  no pre-selected default. **Success needs 80% or more.**
- **M4, no silent match:** no item reaches a total without a recorded confirmation. Checked by
  tests, not by a score.
- All of M1 to M3 reported separately for `index` and `own` labels.
- **The design succeeds if M1 and M3 are met.** If not, the result is reported as it is and the
  final set is not used to adjust anything.
- **What this does not measure:** a human's behaviour. The eval scores the suggestions and the
  questions, not whether a person confirms correctly. A total "if the user picks the key's code
  whenever it is among the 3" is reported as an upper bound, labelled as one.

## Redesign: development on the seen items, and the freeze

Built and tuned on the 135 items already seen (dev, test and the first held-out set); the final
set was not touched. The Census index file (`2017_NAICS_Index_File.xlsx`, SOURCES row 20) was
loaded: 19,723 of its 20,082 terms map to an EPA category and were embedded (165k tokens), covering
1,014 of the 1,016 categories. Two development runs, same 135 items, `suggest_seen_20261217T072304Z`
and `suggest_seen_20261217T073647Z`:

| 112 categorisable + 23 vague | Run 1 (frozen) | Run 2 |
|---|---|---|
| M1: accepted code among the 3 shown (target 85%) | 104 of 112 (93%) | 102 of 112 (91%) |
| M3: vague items asked, no default (target 80%) | 23 of 23 (100%) | 20 of 23 (87%) |
| Default correct, where one was shown (bar 75%) | 26 of 28 (93%) | 71 of 82 (87%) |
| Categorisable items given a default | 28 | 82 |
| Wrong defaults, and vague items given one | 2 and 0 | 11 and 3 |
| Ordinary items asked a question | 84 | 30 |
| Of those, questions that changed nothing (the first suggestion was already right) | 61 | 21 |

- **Before the index** (titles only, the previous retrieval): an accepted code was within the top 3
  for 64% of these items and the judge's single pick was right for 71%. With the index it is 93%.
  An accepted code is among the 10 candidates for 111 of 112 items; the misses are the judge's
  ranking, not retrieval.
- **Run 2 changed one thing:** the judge was told not to ask about the seller or sales channel
  (retail, wholesaler) and not to ask when its first suggestion clearly fits. 43 of run 1's 84
  questions were about the seller, and 61 of the 84 were unnecessary. Run 2 asked far fewer, but it
  also pre-selected far more answers, and some were wrong.
- **The trade-off is friction against how easily a wrong category can pass.** Pricing it with the
  author's weighting (a wrong or vague default accepted counts 5, an item the user must choose
  counts 1), in the worst case where every default is accepted unread: run 1 costs 94, run 2
  costs 100. At a weighting of 3 run 2 is cheaper (72 against 90), at 10 run 1 is (104 against
  170). So it is a product decision and not an accuracy one.
- **The author chose run 1** (2026-12-17), the original prompt: asking too much is visible and
  costs seconds, a wrong category is silent in a total, and being asked is the safeguard.
  Run 2's prompt is not in the code. Its run file is kept as the record.
- **Frozen:** `SUGGESTION_DESIGN_FROZEN = True`, top 10 candidates, three suggestions, the run 1
  judge instruction (fingerprint `a8cfc9068e5c9a53`). Nothing further is tuned. The final set is
  run once next, with the criteria committed above, and reported whatever it shows.
- **Not independent evidence:** these runs are on items that informed the design, and 112 of the
  items were used to choose between two prompts. They show the design works; the final set shows
  how well.

## Evidence (final set, run once, never built or tuned on)

81 new purchases, labelled by the author on 2026-12-17 (`label_source` recorded per item: 44 from the
Census index, 37 from the author's own reading; 22 `NONE`). Run once on the frozen design at commit
`724c271`, clean tree: `suggest_final_20261217T082626Z.json`. The criteria are those committed in
`9d2ed12`, before the eval was written.

| 59 categorisable + 22 vague | All | Label from the index | Label the author's own |
|---|---|---|---|
| **M1:** an accepted code among the 3 suggestions (success: 85%) | **51 of 59 (86%)** | 39 of 44 (89%) | **12 of 15 (80%)** |
| **M3:** vague items asked, no default (success: 80%) | **22 of 22 (100%)** | n/a | 22 of 22 |
| Default correct, where one was shown (bar: 75%) | 16 of 18 (89%) | 13 of 15 | 3 of 3 |
| Categorisable items given a default | 18 of 59 | 15 of 44 | 3 of 15 |
| Accepted code among the 10 candidates (the retrieval ceiling) | 57 of 59 | 42 of 44 | 15 of 15 |

**Both success criteria are met, and M1 narrowly.** 51 of 59 is 86.4%; one fewer would have been
84.7% and a fail. With 59 items the 95% range around 86% is roughly 75% to 93%, so this shows the
design works, not that it reaches 85% in general.

- **The fair test is weaker than the headline.** On the 15 categorisable items the author labelled
  from their own reading, coverage is 12 of 15 (80%), below the 85% bar. That group is small. The
  index-labelled group scores 89%, and may be flattered by the matcher and the labels sharing a
  source. Of the 8 misses, 3 were `own` labels and 5 `index`.
- **Against the seen items it is lower, as expected for unseen ones:** 93% on the 135 seen items.
- **Retrieval is not the limit.** An accepted code was among the 10 candidates for 57 of 59 items;
  for 6 of the 8 misses it was a candidate the judge did not rank in its top 3 (pandan leaves, fish
  balls, coconut milk, glutinous rice, beer in bottles, office stationery).
- **No silent matches.** Nothing reaches a total without the user choosing a category (tests). The
  2 wrong defaults shown ("beer in bottles" to packaged-beer stores, "insurance for the delivery
  van" to van rental) are a risk only if a user accepts them unread. No vague item got a default.
- **The judge still asks a lot:** 41 of 59 ordinary items came with a question, so the user chooses
  a category for most items. The author chose this (run 1, above) as the safer design.
- **The upper-bound total is 67% of the key's kg** (26,329 of 39,440 kg CO2e) if the user picks the
  author's code whenever it is among the 3 suggestions, against 94% on the seen items. The 8 missed
  items carry a third of the emissions because their random amounts were large. It is an upper bound
  and says nothing about how a person would choose.

**Compared with the design it replaces** (confidence-gated, silent): on the earlier 81-item held-out
set that design matched 29 of 66 exactly, 5 wrongly and 3 vague items wrongly, with all 8 errors
confident and unseen by anyone. The new design puts an accepted code in front of the user for 86% of
items on new data, asks about every vague one, and cannot pass an unchosen category into a total. It
costs the user a choice on most items. The two use different measures and different items, so
this is a description of two behaviours, not a like-for-like score.

**What was not measured:** a person's behaviour. The eval scores what is suggested and asked, not
whether a person picks correctly, accepts a wrong default, or tolerates being asked. The ledger
total under this design has not been re-measured: the earlier ledger eval drove the previous matcher
and was retired.

## The retune: selection rule (written and committed before the pool sweep)

The author labelled the 81 held-out items on 2026-12-16 (every row labelled, 15 `NONE`, no
code outside the EPA list; inputs unchanged from the generated worksheet). Nothing has yet
been run on the pool with this rule or on the holdout. The rule, fixed here first:

- **What is chosen:** the confidence threshold only, from the grid already in
  `scripts/eval_spend.py` (`CONFIDENCES`: eight values from 55 to 95 per cent, listed in the file).
  `TOP_K` stays 10 and the retrieval floor stays 0.30: retrieval was not the problem on test,
  and the floor has never fired. Fewer free choices on 54 items means less to overfit.
- **Cost of an outcome, on the 54-item pool (dev + test):** a wrong match, or a vague item
  that gets matched, costs **5**, the author's weighting (a silent wrong number in a total is
  five times as bad as an item the user is asked about). A categorisable item put back costs
  **1**. Exact, acceptable, and a vague item correctly put back cost **0**.
- **The choice:** the grid value with the lowest total cost. A tie goes to the higher (stricter)
  confidence.
- **An adequacy check, fixed now:** the baseline is putting back every categorisable item
  (cost = the number of categorisable items, 46). If the lowest cost is **not at least 25%
  below that baseline** (above 34.5), the conclusion is that the judge's confidence is not an
  adequate gate: the values are not adopted as "good", the result is reported, and the next step
  is a different design, decided with the author.
- **After the choice:** set the threshold, add `test` to `TUNED_ON`, freeze. Then the holdout
  is run **once**, for matching and for the ledger total, and reported whatever it shows, with
  the same cost computed on it. The pool figures are tuning results and are labelled so.

## Evidence (held-out split, run once, never tuned on)

The 81 items were labelled by the author on 2026-12-16, after the first test result existed
(recorded per item as `labelled_on`). The thresholds were frozen and committed first (`d3a5d63`);
both runs were then made on that clean tree. A first attempt at the matching run hung for about
30 minutes and was stopped, and a second crashed when the database dropped the connection, both
before writing any result; the run is the third attempt, resumed from the per-item cache.
`spend_holdout_20261216T173316Z.json`, `ledger_holdout_20261216T173747Z.json`.

| Held-out, top 10, confidence 0.90 | |
|---|---|
| Categorisable items | 66 |
| Exact | **29** |
| Acceptable (an accepted alternate) | 0 |
| Wrong | **5** |
| Put back | **32** (26 below the confidence threshold, 4 declined by the judge, 2 by the retrieval floor) |
| Vague items (15), put back / wrongly matched | 12 / **3** |
| **Cost** (wrong or vague matched = 5, put back = 1) | **72**, against a baseline of 66 |
| Author's label among the 10 candidates | 56 of 66 (an acceptable code: 58) |
| Judge's pick was the label or an alternate, before any threshold | 44 of 66 |

**The pre-registered adequacy check fails on held-out data.** The rule asked for a cost at least
25% below putting every categorisable item back (66, so 49.5 or less). The result is 72, 9% above
it: under the author's own weighting, doing nothing would have scored better. The same rule on the
pool, which the value was tuned on, gave 24 against 46.

Why, from the per-item data (descriptive only; nothing here was used to choose a setting):

- **The 8 bad matches were all confident:** the 5 wrong and the 3 vague items matched had
  confidence between 0.91 and 0.98. No confidence threshold stops them. Examples: dried shiitake
  to mushroom farming (0.95), tomato ketchup to prepared sauces (0.98), flowers to retail florists
  (0.98); "dining tables", "dishwasher" and "cleaning cloths and mops", which the author labelled
  as too vague (commercial or household, which kind), were matched at 0.92 to 0.96.
- **Of the 26 items put back for low confidence,** 14 were correct picks (confidence 0.62 to
  0.89) and 12 were wrong picks the threshold rightly stopped. Correct and incorrect picks overlap
  across the whole range, so loosening it would trade one error for the other.
- **Retrieval is not the main limit:** the label was a candidate for 56 of 66 items. The retrieval
  floor fired for the first time on this set ("fresh chilli" and "yoghurt", best similarity 0.28),
  and for "fresh chilli" the judge had picked the right category.
- **Pool and dev overstate.** 15 of 23 exact on dev, 10 of 23 on test, 29 of 66 on held-out.

The ledger eval on the same 81 rows (9 ledgers, both layouts): **all 9 classified, 81 of 81 rows
exact in every field, no extra rows, page totals 9 of 9.** Categorising the rows read gave the same
29 / 0 / 5 / 32 and 3 vague matched. The chain total was **29,609.53 kg CO2e** from 37 matched
rows, against **62,369.77** at the author's labels. Of the 32,760.24 kg gap, **28,784.81** is the
32 items put back, **5,130.89** the 5 wrong matches (their factors differ from the labelled ones),
and **+1,155.47** the 3 vague items that were matched and so added spend the key leaves out. The
tool's total equals its recomputation from its own returned inputs.

**What this means.** The reading of documents and the arithmetic are sound. The step that chooses a
category, with the model's confidence as the only gate, is not: it both misses much of what it could
match and confidently matches what it should refuse. Spend-based figures from it are a lower bound
at best. Options for a different design, none tried, none to be evaluated on this held-out set again
(it has been seen):

1. Make the judge say what would change its answer (commercial or household, which kind), and put
   the item back when the description does not settle it.
2. Ask the judge twice, differently, and accept only agreement.
3. Show the user the top candidates for every item and let them confirm, using the model for
   ranking only.
4. Give retrieval richer text per category (NAICS index terms), which would help the 10 items
   whose label was not among the candidates.

Any of these needs a new labelled set to be measured fairly; this one now counts as seen.

## The retune: result on the pool

Run once, after the rule above was committed (`110130b`): `spend_pool_20261216T112940Z.json`,
the 54-item pool (46 categorisable, 8 vague), top 10 candidates, floor 0.30. These are **tuning
results**, not held-out ones.

| Confidence (%) | Exact | Acceptable | Wrong | Put back | Vague matched | Cost |
|---|---|---|---|---|---|---|
| 55 | 32 | 2 | 9 | 3 | 1 | 53 |
| 60 | 32 | 2 | 8 | 4 | 1 | 49 |
| 70 | 31 | 2 | 8 | 5 | 1 | 50 |
| 75 | 31 | 1 | 4 | 10 | 1 | 35 |
| 80 | 29 | 1 | 4 | 12 | 1 | 37 |
| 85 | 28 | 1 | 3 | 14 | 0 | 29 |
| **90** | **25** | 1 | **1** | 19 | 0 | **24** |
| 95 | 19 | 1 | 0 | 26 | 0 | 26 |

- **The rule selects 0.90, the value already in place.** The retune confirms it; it does not
  change it. The adequacy check passes: the cost of 24 is 48% below the baseline of 46 (putting
  back every categorisable item), against the required 25%.
- **What 0.90 costs is plain in the table.** Of 46 categorisable items, 19 are put back; the
  looser settings buy more exact matches at the price of 3 to 9 wrong ones. With a wrong match
  weighted at 5, the strict end wins, and at 0.95 the cost starts to rise again.
- **Before any threshold:** the author's label was among the 10 candidates for 40 of 46 items,
  and the judge picked it or an alternate for 35 of 46. The limit on this data is the judge's
  confidence, not retrieval.
- `TUNED_ON` is now `("dev", "test")`, which opens the holdout gate. The holdout is run once,
  next, and reported whatever it shows.

## Re-measurement of the older evals (17 Dec 2026)

The redesign added `purchase_ledger` to the classifier and grew the system prompt, which changes the
extraction request (hash `1788ce3e` became `f4b39c5a`) and the agent's instructions, so the Tier 2
results and the peer agent cases were measured on code that no longer exists. They were re-run at
`0a9d4bc` with nothing tuned in response; the numbers are in the README ("Re-measured after Tier 3
Block 2"). Summary: the pipeline emissions figure is **166 of 166** again (kind 166, activity 166),
the 107-document end-to-end scenarios are **107 of 107** with all six year-level checks matching in
each of 3 scenarios, the 21 calculation-level scenarios are **21 of 21** with the Makan Mates
figures to the digit, both flow checks are 4 of 4 on all six checks, and the peer agent cases pass
every automatic check **3 of 3 in all 4 cases** (FLCT total Scope 3 was 2 of 3). Field-level counts
moved slightly in the good direction (electricity 81 of 82, LPG 41 of 42, fuel 31 of 42; failures
25, against 29), but this was a fresh reading and the earlier figures were a re-score, so the two
are not strictly comparable. The held-out layout was not re-run (scored once, by rule). Methodology
and peer retrieval were not re-run: nothing they depend on changed.

## Ledger total under suggest-and-confirm: rules fixed before the run (18 Dec 2026)

The recorded ledger runs (dev, test, holdout) used the previous matcher, which categorised on its
own. The redesigned matcher cannot produce a ledger total without a person confirming each row,
so those results do not describe it. This section fixes, before anything is run, how the total
is re-measured with a simulated person. Nothing below is changed after the results are seen; if a
defect in the eval itself is found, it is fixed, the run is repeated, and both are reported.

**What is run.** The same 15 ledger PDFs (dev, test and holdout items; there are none for the
final set). Each page is read by the real extraction pipeline; each row goes through
`match_spend_item` (suggestions), then a scripted user confirms or declines, then one
`calculate_emissions` call totals the confirmed rows, as the agent does.

**Reference.** `T_key` per ledger: every categorisable row at its hand-labelled category, using the
exact-SQL factor and the same recorded exchange rate. Rows whose label is NONE add nothing.

**Two simulated users, both scripted, neither a measurement of people.**
- *Upper bound ("perfect user"):* confirms the key's main category if it is among the suggestions,
  otherwise an alternate code the key accepts, otherwise declines. Declines every NONE row.
- *Lower bound ("lazy user"):* confirms the pre-selected default, always, without looking. If the
  matcher offered no default (it asked a question instead, or suggested nothing), the row stays
  unconfirmed and contributes nothing. A default offered for a NONE row is confirmed, and its kg
  counts, wrongly.

The scripted user may read the key only to choose among what was suggested; nothing it does is fed
back to the matcher. Both results are labelled simulated.

**The old matcher** is scored from its recorded runs (no rerun), after checking by hash that the
ledger PDFs and key are the ones those runs used. Its per-ledger total is the sum of the kg it
counted on that ledger's rows.

**Scored, for the old matcher and both simulated users alike.**
1. Share of the true kg reached: sum of `T` over the 15 ledgers divided by the sum of `T_key`.
2. Ledgers within tolerance: `T` within ±15% of that ledger's `T_key` (two-sided, so an overshoot
   fails as an undershoot does); reported as "n of 15", also per split.
3. For each row counted wrongly or not at all, which case it is (not read, declined, category
   not offered, wrong category confirmed, a NONE row counted).

No pass bar is set: this is a descriptive comparison of three behaviours on the same ledgers, and
is reported whatever it shows.

**Limits stated in advance.** All 15 ledgers use items the design was developed on, so both
simulated results are likely optimistic against fresh data. One labeller. Clean ledger documents
only. A perfect user and a lazy user bracket real behaviour; they do not measure it.

### Result (run 18 Dec 2026, commit `6db4d97`, clean tree; `ledger_total_20261218T083811Z`)

The run first stopped on a dropped database connection; the script raises rather than score a
partial run, nothing was seen, and the rerun (readings and rankings cached) is the one reported.
The recorded old runs used the same ledger PDFs (hashes match, all three) but not the same key
file: the label review and the final set changed it since. `T_key` here is the current key for all
three behaviours, so the old matcher's two rows that the review turned into NONE count against it
as rows counted that the key says have no category; this is stated, not corrected. All 135 key
rows were read for both users.

| Behaviour | Within ±15% | Share of true kg | dev | test | holdout |
|---|---|---|---|---|---|
| Old matcher (recorded) | 1 of 15 | 51.4% (51,221 of 99,608 kg) | 0 of 3 | 0 of 3 | 1 of 9 |
| Lazy user | 0 of 15 | 25.8% (25,703 kg) | 0 of 3 | 0 of 3 | 0 of 9 |
| Perfect user | 12 of 15 | 94.5% (94,090 kg) | 3 of 3 | 2 of 3 | 7 of 9 |

Rows (135 in all): perfect user, 104 confirmed (102 the key's code, 2 an accepted alternate), 8
declined because no accepted code was suggested, 23 NONE rows left out (correct). Lazy user, 28
confirmed (26 right, 2 wrong category), 84 categorisable rows had no pre-selected default so
were not counted, 23 NONE rows left out; it never confirmed a NONE row. (`no_default` in the run
file means "nothing confirmed" for both users; for the perfect user it is a code not offered.)

The three perfect-user ledgers outside tolerance each lose one or two rows whose code the
suggestions did not contain: ledger_006 (commercial refrigerator, 68.2%), ledger_007 (garlic and
ginger, salmon fillets, 81.9%) and ledger_015 (flowers for the tables, the only categorisable row
there was 0 counted, 0.0%). The 8 misses are named in the run file.

What this says and does not say. With a user who always chooses correctly from what is offered,
the new design reaches nearly the whole total and 12 ledgers of 15, where the old matcher on its
own reached about half and 1 of 15. With a user who accepts only what is pre-selected it reaches a
quarter, because the judge pre-selects a default for few rows: the design does not produce a
ledger total without the user's answers, which is its purpose. A person's behaviour lies between
the two and was not measured. The 15 ledgers are made of items the design was developed on
(the unseen final set's item-level upper bound was lower, 67%), so 94.5% is optimistic.

## Five suggestions: the change, the criteria and the baseline (fixed 18 Dec 2026, before the change is built)

**Why.** On the final set the right category was among the judge's three suggestions for 51 of 59
items by the pre-registered rule; of the 8 misses, 6 had an accepted code among the ten retrieved
candidates, at ranks 1 to 4 (the other 2 had none). The loss is in the ranking and the cut-off at
three, not in retrieval. The author chose one change: **show five suggestions instead of three**,
and keep the default rule fixed.

**The change, and only this.** `SUGGESTIONS_SHOWN` 3 becomes 5. In `JUDGE_INSTRUCTION` the line
"Rank up to three candidates" and in `CategoryRanking.suggestions` the description "Up to three"
become "five"; the text that tells the agent and the tool description "up to three" is updated to
match. Nothing else in the prompt, the retrieval, the thresholds or the schema changes.

**The default rule is not touched in code.** A default is pre-selected only when the judge sets no
question (`needs_to_know` is null), and it is the first suggestion. Because the prompt text changes,
the judge's behaviour on questions and first suggestions could still shift, so that is measured,
not assumed (criteria A2 and A3).

**Baseline: the current design (three suggestions, fingerprint `a8cfc9068e5c9a53`) on all 216
items whose results have been read** (dev, test, holdout and final; `suggest_developed_20261218T103217Z`,
commit `dbbea2c`, clean tree, rankings from the cache): M1 **155 of 171** (91%); defaults
pre-selected for 46 of 171, **42 right and 4 wrong**; vague items (45) all asked, **none given a
default** (M3 45 of 45). By label source: `index` 39 of 44, `own` 12 of 15. These items are
development data: the final set's misses were read, so it is no longer unseen.

**Criteria for adopting the change, all on those 216 items, one run of the new prompt:**
- **A1 coverage:** at least 5 more items covered than the baseline, M1 at least **160 of 171**.
- **A2 no more wrong defaults:** at most **4** pre-selected defaults whose code is not accepted.
- **A3 no default on a vague item:** **0** of the 45 vague items given a default (M3 stays 45 of 45).

If all three hold the change is adopted and the design frozen. If any fails it is not adopted,
three suggestions stay, and the result is recorded. There is no second attempt: this is the one
variant, so there is nothing to select between, and no further prompt edit is made after seeing
the result. A defect in the eval itself is fixed and the run repeated, with both reported.

**Then the unseen set (`final2`, 83 items, labelled by the author before any output on it was
seen), run once**, only if the change is adopted. The same judge output is reported two ways: the
five suggestions shown, and its first three only, so the effect of suggestions 4 and 5 is read on
identical rankings. Success is the earlier bar, on the five: M1 at least 85%, M3 at least 80%,
default right at least 75% where one is shown; and the five must not have more wrong defaults than
the three. The result is reported whatever it shows. Limits stated in advance: one labeller; the
unseen set is small (83 items), so a difference of one or two items is within noise; the
three-suggestion figure on it comes from the five-suggestion judge, not from the old prompt.

### Result on the 216 developed items, and the freeze (18 Dec 2026)

One run of the changed prompt (`suggest_developed_20261218T105426Z`, commit `84f0c96`, clean tree,
fingerprint `483800cd56abb40e`; baseline `suggest_developed_20261218T103217Z`). **All three criteria
hold, so the change is adopted and the design frozen.**

| | Baseline (3 shown) | Five shown | Criterion |
|---|---|---|---|
| A1 coverage, M1 | 155 of 171 (91%) | **164 of 171 (96%)** | at least 160: met |
| A2 wrong defaults | 4 | **4** | at most 4: met, at the limit |
| A3 vague items given a default | 0 of 45 | **0 of 45** | 0: met |

By label source: `index` 42 of 44 (was 39), `own` 13 of 15 (was 12). The kg-weighted upper bound
rose from 86% to 91% of the key's emissions (an upper bound that assumes the person picks the key's
code whenever it is offered).

What the five-versus-three comparison says. The same new judge's first three suggestions cover 158
of 171, so about 3 items of the gain came from the changed prompt's different ranking (the judge is
not deterministic and a changed prompt reorders it) and 6 from the fourth and fifth suggestions.
The first accepted code was first for 131 items, second for 20, third for 7, fourth for 4 and fifth
for 2; it was not shown for 7. Of those 7, 3 had no accepted code among the ten candidates at all
(flowers for the tables, cleaning spray bottles, insurance for the delivery van).

**A side effect the criteria did not cover: fewer defaults.** The judge pre-selected a default for
**37** categorisable items, against 46, and asked a question about **134 of 171**, against 125. The
count of wrong defaults did not rise (4 either way) and no vague item got one, but 22 items lost a
default and 13 gained one, so the change is more than a one-sided shift. More questions and fewer
ready-made answers means a lazy user confirms less than before; the ledger totals above were
measured with the three-suggestion design and would be lower for that user. This is recorded, not
tuned away: the default rule was to stay fixed, and it did.

The design is frozen at five suggestions (`SUGGESTION_DESIGN_FROZEN` is true). The next measurement
is the unseen `final2` set, run once.

### The unseen set is labelled and committed before it is run (18 Dec 2026)

The author labelled `final2` (83 items, `spend_217` to `spend_299`) from the worksheet generated by
`make_final2_worksheet.py`, before any model output on these items existed and without sight of any.
The exporter validated every code against the EPA categories and the key now holds 299 items:
27 dev, 27 test, 81 holdout, 81 final and 83 final2, of which 28 of the 83 are labelled NONE and 55
categorisable. The labels are committed, with the key's hash, before the run; the run is made once.
`final2` has no ledgers by design, so `test_every_key_item_appears_in_exactly_one_ledger` skips it.

### Result on the unseen set `final2`, run once (18 Dec 2026)

Run `suggest_final2_20261218T111102Z`, commit `35859ca`, clean tree, design frozen, fingerprint
`483800cd56abb40e`, labels committed before the run. 83 items: 55 categorisable, 28 vague.

| Measure | Five shown | First three of the same output | Bar |
|---|---|---|---|
| M1: an accepted code among the suggestions | **52 of 55 (95%)** | 50 of 55 (91%) | 85%: met |
| M3: vague items asked, no default | **28 of 28** | 28 of 28 | 80%: met |
| Default right, where one was shown | 6 of 6, but only 6 of 55 got a default | 6 of 6 | 75%: met |
| Wrong defaults (must not exceed the three's) | **0** | 0 | met |

By label source: `index` 42 of 43, `own` 10 of 12 (83%; 12 items). Upper bound, if the person picks
the key's code whenever it is offered: **42,502 of 45,100 kg CO2e (94%)**. First accepted code was
first for 45 items, second for 5, fourth for 2; not shown for 3.

The 3 misses are kailan, parchment sheets for the steamers and floor cleaner. **None had an
accepted code among the ten retrieved candidates**, so on this set the loss is retrieval, not
ranking: the judge showed an accepted code every time one was available.

**What this does and does not show.**
- All pre-registered bars were met with room (47 of 55 were needed for M1; 52 were reached). The
  design was developed on other items and this set was unseen, so the 95% is the honest figure,
  not the 96% on the 216 development items.
- The controlled comparison is the same judge output shown five ways and three ways: 52 against
  50 of 55. Two items on 55 is within noise; it supports "suggestions 4 and 5 did not hurt and
  helped a little", not a measured gain. The earlier final set's 86% is a different set of items
  and a different labelled mix, so the two figures are not compared as a trend.
- **The cost, again: the judge asks a question about 49 of the 55 categorisable items** and
  pre-selects a default for 6. The user chooses for almost every item. A lazy user would confirm
  very little, so the ledger total with no user effort is lower than the three-suggestion
  design's was, and a total needs the person's answers. That was the earlier decision and is
  unchanged.
- One labeller; 83 items; a person's choices were not measured.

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

## What is open, and what is a known limit

**Open (to be done):** (the ECB's own terms, formerly open here, were read on 21 Dec 2026: SOURCES row 19.)
1. **The Census NAICS index's page usage terms are unseen.** The file was read; SOURCES row 20 stays
   below `verified from primary` until the page's terms are. The Census API's Terms of Service was
   supplied on 21 Dec; it covers the API, which is not used, so it does not close this. The general "Policies and Notices"
   index, also supplied, is a list of links and states no reuse terms (it says there is no required
   citation style), so it does not close it either.

**Known limits (stated, not planned work):**
- **One labeller, small sets.** 299 items by one person; the unseen set has 83 (55 categorisable),
  so a difference of an item or two is noise. A person's choices were not measured.
- **The user chooses nearly every category.** The judge asks a question on 49 of 55 unseen
  categorisable items and pre-selects a default for 6. A total needs the person's answers.
- **Retrieval misses are rare and left alone.** The right category was missing from the ten
  candidates for 6 of the 226 categorisable items measured (about 3%), so retrieval could add at
  most about 3 points to a 95% result; not worth another unseen set.
- **The ledger total was simulated, on items the design was built on**, so the perfect-user figure
  is optimistic. Clean ledgers only: two layouts, no holdout layout, no scanned or photographed
  tier. The ledger total has not been re-measured with the five-suggestion design.
- **The first matcher's recorded runs were on an uncommitted working tree** (marked in the run
  files); the redesign's runs are clean.
- **Factors are US, 2022 dollars, unadjusted**, and a Singapore business's supplier mix is not an
  American one. The figures are indicative.

The older document kinds and the peer agent cases were re-run on 17 Dec 2026 (see above).
