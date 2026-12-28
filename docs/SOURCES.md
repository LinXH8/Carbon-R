# Sources

Every dataset and reference document Carbon R relies on, with its provenance and
verification status. Per rule 5 in [CLAUDE.md](../CLAUDE.md), a value is `secondary only`
until it has been read from the publisher's own document, and must not be presented as
established until then.

**No file listed here is committed.** Source documents live in git-ignored `data/raw/`.

Source texts are stored only in the private database: the Supabase public API is disabled for every `public`-schema table (RLS on, `anon` and `authenticated` revoked, migration `0010`), and `tests/test_public_api_locked.py` fails if that stops being true.

| # | Source | Publisher | Used for | Retrieved | Status |
|---|--------|-----------|----------|-----------|--------|
| 1 | [Singapore Energy Statistics 2025, Ch. 2](https://www.ema.gov.sg/resources/singapore-energy-statistics/chapter2) | EMA | Scope 2 grid emission factor | 2026-10-15 | **verified from primary** |
| 2 | [GHG Protocol Corporate Standard (revised)](https://ghgprotocol.org/corporate-standard) | WRI / WBCSD | Methodology; `search_methodology` corpus (local only) | 2026-10-16 | obtained — terms read; skim pending, see guide |
| 3 | [GHG Protocol Scope 2 Guidance](https://ghgprotocol.org/scope-2-guidance) | WRI | Location- vs market-based method; `search_methodology` corpus (local only) | 2026-10-16 | obtained — licence read; skim pending, see guide |
| 3a | [GHG Protocol Scope 3 Standard](https://ghgprotocol.org/corporate-value-chain-scope-3-standard) | WRI / WBCSD | `search_methodology` corpus (local only) | 2026-10-22 | obtained — terms read |
| 4 | [IRAS — 2024 GST Rate Change Guide (1st ed.)](https://www.iras.gov.sg/media/docs/default-source/e-tax/etaxguide_2024-gst-rate-change---a-guide-for-gst-registered-businesses_1st-edition.pdf) | IRAS | Synthetic bill GST line | 2026-10-16 | **verified from primary** |
| 5 | [NCCS — Carbon tax](https://www.nccs.gov.sg/singapores-climate-action/mitigation-efforts/carbontax/) | NCCS | Tier 3 carbon-tax insight line | 2026-10-16 | **verified from primary** |
| 6 | SG non-residential tariff *structure* (flat rate per tension category) | — | Shape of `synthgen` bills | — | **secondary only — VERIFY** |
| 7 | Low-tension / high-tension supply threshold | — | `synthgen` plan assignment | — | **secondary only — VERIFY** |
| 8 | Singapore postal sector ↔ area mapping (first two digits) | — | Constraining `synthgen` addresses | 2026-10-16 | **secondary only — VERIFY** |
| 9 | [UK GHG Conversion Factors 2026](https://www.gov.uk/government/publications/greenhouse-gas-reporting-conversion-factors-2026) | DESNZ | Scope 1 LPG, diesel, petrol factors | 2026-10-18 | **verified from primary** |
| 10 | [UK GHG Conversion Factors 2025](https://www.gov.uk/government/publications/greenhouse-gas-reporting-conversion-factors-2025) | DESNZ | Scope 1 factors, prior publication year | 2026-10-18 | **verified from primary** |
| 11 | Whether Singapore pump fuel is blended with biofuel ([NEA news release, 24 Jul 2018](https://www.nea.gov.sg/media/news/news/index/singapore-to-introduce-limits-on-additives-in-petrol-and-diesel); Environmental Protection and Management (Vehicular Emissions) Regulations, Part IIIA) | NEA; Singapore Statutes Online | Mineral vs average-blend DESNZ rows | 2026-12-29 | **partly verified from primary; the assumption stays** (see section 9: the Eighth Schedule read, version current at 29 Dec 2026: FAME capped at 7 vol% in diesel, so pump diesel may be B0 to B7; the regulations contain no blending requirement; the fuel actually sold is not established) |
| 12 | GST treatment of Singapore pump prices and fuel-card statements | — | `synthgen` fuel-card money lines | — | **secondary only — VERIFY** |
| 13 | Common Singapore LPG cylinder sizes and pricing basis | — | `synthgen` LPG invoice shape | — | **secondary only — VERIFY** |
| 14 | How Singapore bills show credits, balances brought forward and GST-inclusive headlines; LPG per-delivery billing | — | `synthgen` v1 quirk shapes | — | **not claimed — fictional** |
| 15 | Whether a Singapore tax invoice in a foreign currency must also show the GST amount in SGD (IRAS) | — | `usd_invoice` scenario pages | — | **not claimed — VERIFY** |
| 16 | Peer sustainability reports and two issuers' workbooks, 12 STI companies (16 files; list in `data/peer_sources.json`) | Each issuer | `search_peer_disclosures` corpus (local only); the 170 + 53 figures served by `lookup_peer_disclosure` | Before 2026-10-23; the two workbooks 2026-11-10 | **170 + 53 figures verified from primary** (each against its cited page or cell, as self-reported); the rest of the reports used as prose only |
| 17 | [Straits Times Index constituents](https://www.sgx.com/indices/products/sti) | SGX | That the 12 peer companies are STI constituents | 2026-11-10 | **verified from primary** (all 12 listed) |
| 18 | [Supply Chain GHG Emission Factors v1.3 by NAICS-6](https://doi.org/10.23719/1531143) (CO2e file) | US EPA ORD | Spend-based Scope 3 factors (`jurisdiction='US'`) | 2026-12-14 | **verified from primary** (file and documentation read; values not yet loaded) |
| 19 | [Frankfurter exchange-rate API](https://frankfurter.dev) (ECB reference rates, `providers=ecb`) | Frankfurter (rates: European Central Bank) | `convert_currency`: spend-date SGD to USD | 2026-12-15 | **verified from primary: Frankfurter's licence page and the ECB's own disclaimer and copyright page read (2026-12-21)** |
| 20 | [2017 NAICS Index File](https://www.census.gov/naics/) (`2017_NAICS_Index_File.xlsx`) | US Census Bureau | Category suggestion for spend-based Scope 3: plain-language terms mapped to 2017 NAICS codes | 2026-12-17 | **file read; the Census Bureau's own public-use statement read (2026-12-21); the NAICS downloadable-files page seen top to bottom (2026-12-29): no usage note on it** |
| 21 | OpenAI API pricing: [pricing page](https://developers.openai.com/api/docs/pricing?latest-pricing-expanded=true) (`gpt-5.4-mini`) and [`text-embedding-3-small` model page](https://developers.openai.com/api/docs/models/text-embedding-3-small) | OpenAI | Cost per run in the README: tokens recorded by the runs times these prices | 2026-12-29 | **verified from primary: both pages read as screenshots (2026-12-29); standard speed, short context, per 1M tokens. The table lists `gpt-5.4-mini` without the date suffix of the model run (`-2026-03-17`); the same price is assumed** |

---

## 1. EMA grid emission factor — verified from primary

**Local copy:** `data/raw/ema/SES_2025_tabular.xlsx`, sheet `T2.4` (git-ignored).
**Table title:** "Electricity Grid Emission Factor and Upstream Fugitive Methane Emission
Factor, 2005 - 2024". Attributed in-sheet to `Source: Energy Market Authority (EMA)`.

**Unit, verbatim:** `kg CO2 / kWh`

**Definition, verbatim** (footnote 1 to Table 2.4):

> The Grid Emission Factor (GEF) measures the average CO2 emissions emitted per unit of
> net electricity generation in the system by all grid-connected power units. The Build
> Margin (BM) emission factor refers to the average CO2 emissions emitted per unit of net
> electricity generation by the most recently built power units.

The footnote further directs readers to the "Technical Notes and Glossary" section of the
SES publication for more detail on the GEF.

**Series loaded** (all 20 years, `verified = true`, in `scripts/seed_factors.py`):

| 2005 | 2006 | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 |
|---|---|---|---|---|---|---|---|---|---|
| 0.526 | 0.530 | 0.505 | 0.497 | 0.497 | 0.508 | 0.509 | 0.478 | 0.439 | 0.428 |

| 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 |
|---|---|---|---|---|---|---|---|---|---|
| 0.422 | 0.424 | 0.421 | 0.421 | 0.409 | 0.407 | 0.409 | 0.417 | 0.412 | **0.402** |

The full series is loaded rather than the latest year alone because the fallback-year rule
("use the latest published year at or before the document's year, and state the
substitution") cannot be tested against a single row.

**Not loaded:** Build Margin and the Upstream Fugitive Methane factor, both also in Table
2.4. Neither is a location-based Scope 2 electricity factor. Keeping them out of
`emission_factors` removes the chance of a lookup returning the wrong one.

### Resolved: the data.gov.sg "Average Operating Margin" question

The project checklist asked whether the SES series matches the data.gov.sg *Average
Operating Margin* series. **It does — same series, older label.** Do not treat them as
different measures.

Compared across all 16 overlapping years (resource
[`d_3de362b580b2dd2fd50cc1006d4edd4f`](https://data.gov.sg/datasets/d_3de362b580b2dd2fd50cc1006d4edd4f/view)),
rounding its 4-decimal values half-up to the 3 decimals SES publishes, **31 of 32 values
match exactly** (16 GEF + 16 Build Margin):

- `avg_opt_margin_kgco2-per-kwh` ≡ SES `Grid Emission Factor (GEF)`
- `build_margin_kgco2-per-kwh` ≡ SES `Build Margin (BM)`

**But SES remains the only source used here**, for two reasons:

1. The data.gov.sg resource **ends at 2020** (16 rows, 2005–2020; last updated June 2024).
   It has no 2021–2024 values, including the current factor.
2. Its one disagreement is **2020: 0.408 vs SES 0.407** — EMA revised that value and the
   data.gov.sg snapshot never picked the revision up. It is a stale copy, not a second
   opinion.

Consequence for the code: no runtime fallback to the data.gov.sg API, ever. A missing
factor is a `no_results`.

## 2–3a. GHG Protocol standards — obtained, terms read, checklist skim still open

All three PDFs are in `data/raw/ghgp/` and permanently git-ignored — redistribution is not
ours to grant, and the Completion check requires no third-party PDFs in the repo. Each is
registered in the `sources` table (`carbon_r/sources.py`) with the sha256 below, and the
ingest refuses a local file whose bytes differ.

| Id | Document | PDF pages | sha256 | Licence, as stated |
|---|---|---|---|---|
| `ghgp_corporate` | Corporate Standard, revised edition (2004) | 116 | `cfcda4dd…c0fe3c` | "Copyright © World Resources Institute and World Business Council for Sustainable Development, March 2004" — no licence granted |
| `ghgp_scope2` | Scope 2 Guidance (2015) | 120 | `b4f17030…893c894a` | "Copyright 2015 World Resources Institute. This work is licensed under the Creative Commons Attribution-NonCommercial-NoDerivative Works 3.0 License." |
| `ghgp_scope3` | Corporate Value Chain (Scope 3) Accounting and Reporting Standard (2011) | 152 | `c748e352…bded54b91` | "Copyright © World Resources Institute and World Business Council for Sustainable Development, September 2011" — no licence granted |

The Scope 3 Standard was fetched on 2026-10-22 (SGT) from the PDF link on the standard's own
page, `/sites/default/files/standards/Corporate-Value-Chain-Accounting-Reporing-Standard_041613_2.pdf`.
The site also lists a "List of Corrections for Scope 3 Standard", which is not ingested.

**ghgprotocol.org Terms of Use** ("Last Updated: February 2023"), read 2026-10-22, verbatim
in part:

> You also agree that you will not use any robot, spider, rover, scraper, other data mining
> technology or automatic or manual process to monitor, cache, frame, mask, extract data
> from, copy or distribute the Services … or GHG Protocol Content …

> You may not modify, frame, reproduce, archive, sell, … publish by hard copy or electronic
> means, publicly perform, display, disseminate, distribute … or otherwise use the Services
> or the GHG Protocol Content for any public or commercial purpose except as specifically
> permitted by these Terms …

**Decision.** The standards are the local retrieval corpus for `search_methodology`. Their
text is never committed or published: the retrieval eval's anchors are committed as sha256
hashes only (quotes in git-ignored `data/evals/local/`), committed run files hold no passage
text, and a public deployment would show citations rather than passages. Whether local
chunking and embedding is itself permitted is not settled by these terms; permission is to
be requested from GHG Protocol, and this section will record the request and the answer.

These are not numeric claims, so there is no VERIFY status to clear — the open item is
Block 1's own checklist line, *"skim the contents pages,"* which only a human can do.
[docs/ghg-protocol-skim-guide.md](ghg-protocol-skim-guide.md) maps both tables of
contents to what matters for Carbon R, so the skim is five minutes rather than twenty:
Corporate Standard ch. 1, 4, 6 and Appendix A; Scope 2 Guidance §4 (location- vs
market-based), §6.6 (matching factors — the fallback-year rule) and §6.10.

## 4. GST rate — verified from primary

Carried as `GST_RATE=0.09` in `.env`. IRAS's site itself is client-rendered (same
EMA-style problem: the page shell loads but the rate text does not), so the search
instead went to IRAS's own static e-Tax guide PDF, which is not JS-walled.

**Source:** IRAS, *"2024 GST Rate Change: A Guide for GST-registered Businesses"* (1st
edition), retrieved 2026-10-16.

**Quote, verbatim** (para. 1):

> (i) from 7% to 8% with effect from 1 Jan 2023 (first rate change); and
> (ii) from 8% to 9% with effect from 1 Jan 2024 (second rate change).

No further change has been announced since. `GST_RATE=0.09` is correct.

## 5. Carbon tax rate — verified from primary

**Source:** NCCS, "Carbon Tax" page, retrieved 2026-10-16.

**Quote, verbatim:**

> It was raised to S$45/tCO2e with effect from 1 Jan 2026 for 2026 and 2027, with a view
> to reaching S$50-80/tCO2e by 2030.

Needed only for the Tier 3 insight line; the offset percentage is still unconfirmed and
should be re-checked against NCCS when that line is built, since it was not stated on
this page.

**2026-12-21: re-read from four saved pages (git-ignored, in `docs/`); the offset percentage is
now confirmed, and who pays is established.**

1. **NCCS, "Carbon Tax"** (7 pages; "Last updated on 9 July 2026"). Verbatim:
   - "The carbon tax level was set at S$5/tCO2e for the first five years from 2019 to 2023". "...the
     carbon tax was raised to S$25/tCO2e with effect from 2024. It was raised to S$45/tCO2e with
     effect from 1 Jan 2026 for 2026 and 2027, with a view to reaching S$50-80/tCO2e by 2030."
   - Offsets: "Companies may use high quality international carbon credits (ICCs) to offset up to 5%
     of their taxable emissions from 2024."
   - Who pays: "The carbon tax is levied on facilities that directly emit at least 25,000 tCO2e of
     greenhouse gas (GHG) emissions annually." Also "...levied on about 50 facilities in the
     manufacturing, power, waste, and water sectors."
   - How others are touched: "Facilities in other sectors also indirectly face a carbon price on
     the electricity they consume as power generation companies are expected to pass on some degree
     of their own tax burden through increased electricity tariffs." And "On average, with every
     $5/tCO2e increase in the carbon tax level, electricity tariffs could rise by around 1%."
2. **NCCS, Parliamentary Reply by Min Grace Fu, 24 September 2025** (3 pages, a written answer):
   "In 2022, we announced that the Government planned to progressively increase the carbon tax to
   $45 per tonne in 2026 and 2027, with a view to reaching $50 to $80 per tonne by 2030." and "The
   Government reviews the trajectory of our carbon tax rate from time to time ... and will provide
   updates in due course." No rate beyond 2027 is set; $50 to $80 is a view for 2030.
3. **NEA, "Carbon tax: Guide for businesses in Singapore"** (3 pages, last updated 23 November 2026):
   the Carbon Pricing Act took effect 1 January 2019; it was amended (passed 8 Nov 2022) and the
   amendments took effect 1 January 2024. It states no rates.
4. **Carbon Pricing Act 2018, Singapore Statutes Online** (two saved copies). The first, a 7-page
   print (sections 1 to 4 only), was incomplete and is superseded. **The full Act** is
   `docs/Carbon Pricing Act 2018.pdf` (100 pages, "Informal Consolidation – version in force from
   1/10/2026", 2020 Revised Edition, saved 7 Dec 2026 from Singapore Statutes Online; "informal"
   means the Law Revision Commission's consolidation, so Singapore Statutes Online is the
   authoritative text). Read in full where it matters:
   - **s 16(1):** "A tax, called the carbon tax, is charged on the total amount of reckonable GHG
     emissions in any year ... of a business facility that is a taxable facility of any registered
     person in that year."
   - **s 16(2):** "Subsection (1) does not apply if the total amount of the reckonable GHG emissions
     in that emissions year does not attain the second emissions threshold." **Second Schedule,
     Part 1: "The second emissions threshold is 25,000 tCO2e."** (The first threshold, 2,000 tCO2e,
     is the lower one in the same Part; it is not a tax threshold.)
   - **s 16(3):** the tax is A x B, A the CO2e of the reckonable emissions rounded up to the nearest
     tonne, B the rate in the Third Schedule. **Third Schedule, Part 1:** "(a) ... 2023 or any
     earlier emissions year — $5/tCO2e; (b) ... 2024 or 2025 — $25/tCO2e; (c) ... 2026 or any
     later emissions year — $45/tCO2e." So the statute fixes $45 for 2026 **and every later year
     until it is amended**; NCCS's "for 2026 and 2027, with a view to $50-80 by 2030" is the
     Government's stated trajectory, and the Minister says it "reviews the trajectory ... from time
     to time".
   - **Direct emissions only:** s 2(1), "GHG emission", in relation to any business facility, "means
     any greenhouse gas emitted into the atmosphere directly from the business facility". Purchased
     electricity is not a facility's GHG emission under the Act, so a business's Scope 2 is not
     taxable under it.
   - **Payment** is by surrender of fixed-price carbon credits (s 17(2)(a)), valued in the Third
     Schedule, Part 2 ($25 for credits bought in 2025 or 2026, $45 from 2027).
   - **The 5% offset cap is not in the Act.** s 17(3A) lets an eligible international carbon credit
     be surrendered in place of a fixed-price one, "subject to section 33B", and s 33B(1) says the
     total "must not exceed the prescribed limit". 5% is therefore not in the Act itself; it
     is in the regulation that prescribes the limit, read on 2026-12-23 (next bullet).
   - **2026-12-23: the 5% cap read in the regulation itself.** Saved from Singapore Statutes Online
     as `docs/Carbon Pricing (Carbon Tax, Carbon Credits and Reg.pdf` (12 pages; "Carbon Pricing
     (Carbon Tax, Carbon Credits and Registries) Regulations 2020", 2024 Revised Edition,
     "Current version as at 23 Dec 2026"; the user saved it, since automated fetches of the site
     return HTTP 403). Legislative history printed in it: S 330/2020 (in force 1 May 2020);
     S 661/2023 (1 January 2024); 2024 Revised Edition (18 December 2024); S 714/2026 (1 October
     2026). **Regulation 9, "Prescribed limit under section 33B(1) of Act"**, verbatim: "For the
     purpose of section 33B(1) of the Act, the prescribed limit of eligible international carbon
     credits that may be surrendered to pay tax chargeable for any emissions year (as defined in
     section 16(1) of the Act) is 5/100 x A, rounded down to the nearest whole number, where A is
     the numerical value of the carbon dioxide equivalence of the total amount of the reckonable
     GHG emissions in that emissions year, rounded up to the nearest metric tonne." (The fraction
     is typeset as an equation; read from the page image, not the text layer, which drops it.)
     **Regulation 2A**: for s 17(3A), "subject to section 33B of the Act, one eligible
     international carbon credit may be surrendered in place of one fixed-price carbon credit in
     respect of any tax for an emissions year ... that is 2024 or a subsequent year." So the cap
     is 5% of the reckonable emissions for the year, as a number of credits, from emissions year
     2024. Regulation 9 carries no S 714/2026 amendment marker (reg 3 does). NCCS ("up to 5% of
     their taxable emissions from 2024") and MSE's written reply of 26 February 2026 ("ICCs are
     capped at 5% of taxable emissions at the facility-level") agree; the MSE reply adds
     "facility-level", which regulation 9 does not itself say (the tax is charged per taxable
     facility, s 16(1)). NEA's carbon-tax page returned HTTP 404 and was not read.
   - **The 2026 amendment** (Act 28 of 2026, Statutes (Miscellaneous Amendments) (No. 2) Act 2026,
     in force 1 October 2026): the only change this consolidation marks is one deleted definition
     (shown as "[Deleted by Act 28 of 2026 wef 01/10/2026]", its text not shown). It does not touch
     section 16, the thresholds or the Third Schedule.

**Status: verified from primary, including the statute.** Rate: S$45/tCO2e for emissions year 2026,
and by the Act's text for later years until amended (Third Schedule Part 1, with NCCS and the
Minister's written answer). Who pays: a taxable facility whose reckonable direct emissions reach
25,000 tCO2e in a year (ss 16(1)-(2), Second Schedule Part 1, NCCS). Direct emissions only (s 2(1)).
The offset cap, 5% of reckonable emissions from emissions year 2024, is **verified from primary**:
Regulation 9 of the Carbon Pricing (Carbon Tax, Carbon Credits and Registries) Regulations 2020
(above), with NCCS and MSE agreeing. Carbon R's tax note does not mention it, because it matters
only to a facility that pays the tax.

**What this means for the Tier 3 insight line.** A Singapore SME is not a carbon taxpayer: the tax is
charged on large direct emitters, and reaches an ordinary business only through electricity
tariffs. So "Scope 2 tonnes x S$45" must not be presented as tax the business pays or owes, and under the
Act a business's Scope 2 is not a taxable emission at all. If the
line is built it is an illustration (the national carbon price applied to the business's Scope 2
tonnes, computed in Python), labelled as not a liability, with the pass-through stated in NCCS's own
words, and the rate shown with its years (2026 and 2027 only).

## 6–7. Singapore tariff structure and the LT/HT threshold — VERIFY outstanding

`synthgen` v0's bills are shaped as *energy charge at a flat c/kWh for a tension category,
plus a flat monthly service charge, plus GST*. **Every rate, charge, plan name, vendor name
and UEN in `src/carbon_r/synthgen/profiles.py` is fictional** — nothing is quoted from SP
Group, EMA or any Open Electricity Market retailer, and every rendered page says so in a
footer.

What is **not** verified is the claim that this is the real shape of Singapore
non-residential pricing — as against consumption blocks, or time-of-use rates with a
capacity charge for larger accounts. Two consequences:

1. No README, resume or docstring may describe the generator as modelling real Singapore
   tariff structure until this is read from an EMA or SP Group document.
2. **No LT/HT threshold value appears anywhere in the code or docs.** Kranji Cold Store is
   sized at 180,000 kWh/month to be unambiguously a large consumer rather than to sit near
   any particular boundary, so the set stays coherent whatever the real threshold turns out
   to be.

If verification shows block tiers or time-of-use pricing is normal at these account sizes,
that becomes a **Tier 2 layout**, not a correction to v0.

## 8. Postal-sector ↔ area mapping — VERIFY outstanding

Used only to keep fictional addresses internally coherent: a Kranji street should not carry
a Toa Payoh postal code. Unconstrained Faker produced exactly that, plus a 7th-floor car
workshop — recorded as lesson 13 in `docs/synthgen/SYNTHGEN_SPEC.md`.

Sectors used in `src/carbon_r/synthgen/profiles.py`: **52** Tampines/Pasir Ris, **53**
Serangoon Garden/Hougang/Ang Mo Kio, **55** Bishan/Serangoon, **61** Jurong, **72** Kranji.

**Taken from secondary sources only** (property and encyclopaedia sites); SingPost's own
documentation was not read. The cost of being wrong is nil — these are fictional addresses
on documents labelled synthetic, and nothing in the repo asserts the mapping is correct —
but it must not be stated as fact, and must be verified before any claim that the generated
addresses are realistic.

Related: `docs/synthgen/SYNTHGEN_SPEC.md` 1.7 asks for identifiers that are *impossible* to collide with
real ones, and asks that the chosen format be verified as invalid. **ACRA's UEN format page
returns HTTP 403**, so no such verification is available. The vendor UEN is therefore
self-evidently synthetic (`SYN-0000-0001`) rather than realistic-but-assumed-invalid: no
verification is needed to know it is nobody's UEN.

## 16. Peer sustainability reports — 170 + 53 figures verified from primary, prose otherwise

The reports are the primary source for what each company says about itself, and nothing
more: their figures are **self-reported, not independently assured**, under each company's
own boundary and period. Carbon R treats them in two ways.

- **Figures.** 170 table cells from 11 reports of 10 companies were drafted by a vision
  model from page images and each checked by the author against the cited page of the
  issuer's PDF: DBS, CLAR (ESG data pack) and Sembcorp on 2026-10-29; OCBC and UOB on
  2026-11-02; MLT, MPACT, Keppel, ST Engineering and Seatrium (report and databook) on
  the date recorded on each row, in UTC. A further 53 were read by code from the issuers'
  own workbooks for FLCT (ESG Databook FY2025) and CICT (SR 2025 data pack), whose reports
  print no GHG table, and each checked by the author against its cited cell. Only these
  rows reach the agent, through `lookup_peer_disclosure`, which reads the `peer_disclosures_verified` view. They are committed in
  `data/peer_disclosures_verified.json` with their citations. Footnotes on OCBC and UOB
  figures were not reviewed, nor were footnotes from the later reports. Method and
  evidence: docs/blocks/TIER2_BLOCK4.md and docs/blocks/TIER3_BLOCK1.md.
- **Prose.** Everything else in the reports is searched as text by
  `search_peer_disclosures`, quoted verbatim with a page, and never used as a figure.

The two workbooks are figures only: they are not part of the prose corpus. CICT's
workbook names its year only; its dates (1 January to 31 December 2025) are from its
Sustainability Report 2025, confirmed by the author. Its searchable prose is still its
FY2024 report. Each workbook's URL is the landing page it was downloaded from.

## 17. STI constituents — verified from primary

**Local copy:** `data/raw/sti/sgx_sti_constituents_*.png` (git-ignored): screenshots of
the constituents table on SGX's STI page, taken by the author on 2026-11-10, which together
show all 30 constituents.

All 12 peer companies are listed, under these trading names: DBS, OCBC Bank, UOB, CapLand
Ascendas REIT, CapLand IntCom T, Mapletree Log Tr, Mapletree PanAsia Com Tr, Frasers L&C Tr,
Keppel, ST Engineering, Seatrium Ltd, Sembcorp Ind.

The index is reviewed periodically, so this holds as of 2026-11-10, not for the report
years. It describes which companies were chosen; no figure depends on it.

## 18. US EPA supply-chain GHG emission factors v1.3 — verified from primary

**Publication:** *Supply Chain Greenhouse Gas Emission Factors v1.3 by NAICS-6*, U.S. EPA
Office of Research and Development. DOI [10.23719/1531143](https://doi.org/10.23719/1531143).
Release **v1.3.0, 5 July 2024** (the date on the "About" document, and the catalog's
"Dataset Last Updated"). Contact on record: Wesley Ingwersen. The data.gov catalog page was
used to find the files; the files themselves and the documentation are EPA's own
(`pasteur.epa.gov/uploads/10.23719/1531143/`).

**Licence:** EPA Data License and Disclaimer (`pasteur.epa.gov/license/sciencehub-license.html`),
read 2026-12-14. Verbatim: "Unless otherwise specified, all data produced by the U.S EPA is
by default in the public domain and is not subject to domestic copyright protection under
17 U.S.C. § 105." No attribution is required. The page disclaims any warranty on accuracy or
utility. It does not state redistribution terms in so many words; the public-domain status
is what is relied on.

**Local copies** (git-ignored, never committed), retrieved 2026-12-14:

```
data/raw/SupplyChainGHGEmissionFactors_v1.3.0_NAICS_CO2e_USD2022.csv
    sha256 6025a14c4fe16675735efba1683030e4d36011e3973f3c4261f8231aa69c002f
data/raw/epa_docs/Aboutv1.3SupplyChainGHGEmissionFactors.docx
    sha256 15c6d98e95281a6b1db209556581ee70ef7ffad47c6a21b8753d50a23f26e1cd
```

The by-gas file (`..._byGHG_USD2022.csv`) is not used: factors are needed in CO2e only.

**File shape.** 1,016 rows, one per 2017 NAICS 6-digit code. Columns: 2017 NAICS Code, Title,
GHG (always "All GHGs"), Unit (`kg CO2e/2022 USD, purchaser price`), Supply Chain Emission
Factors without Margins (SEF), Margins (MEF), Supply Chain Emission Factors with Margins
(SEF+MEF), Reference USEEIO Code.

**What the documentation states** (read 2026-12-14; the "About" document, 5 July 2024):

- Factors are built from US GHG data for **2022**, with IPCC **AR5** 100-year GWPs, on the
  USEEIO model with the 2017 benchmark.
- The dollar in the denominator is **2022 USD at purchaser prices**.
- They are intended for Scope 3 category 1 (purchased goods and services) and category 2
  (capital goods). Electricity, government and household sectors are excluded.
- v1.3 has no sub-industry detail for waste and remediation: every NAICS 562* code has the
  same factors.
- Usage notes: match the item to the closest NAICS code by its description; multiply dollars
  spent by the factor; **do not add SEF and MEF to SEF+MEF**, which would double count.
- The documentation calls adjusting the factor's dollar year to the spend's dollar year
  **"OPTIONAL but RECOMMENDED"**, by a commodity-specific price index. It also says detailed
  price indices were not available after 2022 at the time of publication.

**Decisions recorded**

- SEF+MEF ("with margins") is the factor used, because it is stated in purchaser prices, the
  price basis of an invoice. SEF and MEF are kept alongside it.
- **No dollar-year adjustment is made.** The adjustment is optional in the documentation, and
  the commodity price indices it needs have not been sourced. Every result states that the
  factor is in 2022 USD and was not adjusted to the spend year.
- Every result using these rows is `jurisdiction = 'US'`, so it is disclosed as a
  non-Singapore factor, and spend-based Scope 3 is labelled indicative with high uncertainty.

**Still open:** the "About" document's Tables 3 to 5 (comparison with v1.2) were not read in
full and are not used. No factor value from this dataset has been loaded yet; each will be
checked against the CSV by `--verify` when the loader is built.

---

## 19. Frankfurter exchange rates (ECB reference rates) — service documentation and ECB terms read

Used by `convert_currency` to turn a spend in SGD into US dollars, the currency of the EPA
factors. Read from Frankfurter's own pages on 2026-12-15 (`frankfurter.dev`, its licence,
methodology, currencies and ECB provider pages); the response shape was checked against a
live call, because the documentation shows none.

**What the documentation states**

- Rates are central-bank reference rates, "published once or a few times a day by each
  source"; the ECB's fix is around 16:00 CET. The API "returns middle rates".
- No API key; "no quotas", rate-limited against abuse; no SLA ("fine for production use if
  you cache responses").
- Software is MIT. Of the data: "Frankfurter doesn't own the rates ... If a provider
  publishes terms of use, they apply." Commercial use is allowed; attribution is not
  required.
- "Rates and the API come as is, with no warranty. Rates can be late, missing, or revised."
  "For tax, accounting, or legal work, check the figure against the provider's own
  publication."
- The default is a blend of many providers that "can shift slightly as new data comes in";
  for compliance it says to use a specific provider's rates. **Carbon R pins `providers=ecb`.**
- Single date, no rate on that date: the latest earlier rate within 14 days is returned and
  its date reported.
- SGD is supported from 1981, USD from 1948.

**Response shape (live call, 2026-12-15):** `GET /v2/rate/sgd/usd?date=2024-05-15&providers=ecb`
returns `{"date":"2024-05-15","base":"SGD","quote":"USD","rate":0.74146}`. A request for
Saturday 2024-05-18 returns `"date":"2024-05-17"`, so the rate's own date is in the response.

**Decisions recorded**

- Every conversion stores the rate, the rate's date, the requested date, the provider and the
  URL. A weekend spend is converted at the previous working day's rate and says so; a rate more
  than 7 days from the spend date is refused (the API would go back 14).
- The rate is a reference mid rate, not what a bank or card charged. Results say so.
- **The ECB's own terms were read on 2026-12-21** from the author's saved copy of the ECB's
  "Disclaimer & copyright" page (2 pages, `docs/Disclaimer & copyright.pdf`, git-ignored; the PDF
  does not show its URL, so the author's saved file is the record). Frankfurter's licence page
  (11 pages, saved the same day) lists the European Central Bank with a link to "Terms", so the
  ECB does publish terms; the saved page is the ECB's own and names the euro foreign exchange
  reference rates in its disclaimer. What it says:
  - Free use of the information, on four conditions: (1) when distributed or reproduced it must
    appear accurately and the ECB must be cited as the source; (2) where it is incorporated in
    documents that are sold, buyers must be told it is free from the ECB's website; (3) if the
    user modifies it (the examples are seasonal adjustment or growth rates) this must be stated
    explicitly; (4) links to the site must load it in the browser's whole window. Documents that
    bear their authors' names are excepted and need prior written authorisation.
  - The ECB "accepts no responsibility or liability" for loss from its published rates and the
    frequency of publication, and says some content may have been drafted with AI tools.
  - Its name and logos must not be used to suggest a banking relationship.
  - How Carbon R stands against them, as read by the author and not legal advice: every
    conversion names the provider (ECB via Frankfurter) and stores the rate, its date and the
    URL, and the result says it is a reference mid rate, so the source is cited and the use of the
    rate to convert an amount is stated. The ECB logo is not used. A product that sold documents
    containing these rates would need condition (2).
- No fallback to another rate source.

---

## 20. US Census 2017 NAICS Index File — file read, Census public-use statement read

Used by `suggest_factor_categories` to find the category a purchase description belongs to: each
plain-language term ("Ketchup, canning") points at the 2017 NAICS code the industry files it under.
The EPA factors (section 18) are filed under the same 2017 codes, so a term maps straight to an
EPA category. The author downloaded the file from the Census Bureau's NAICS site on 2026-12-17.

**What the file is (read from the file itself)**

- `2017_NAICS_Index_File.xlsx`, one sheet `2017NAICS`, SHA-256
  `fb3b428300f698aa3d623e1a0edc50aaa3b729e930b7cdc22851825f487fb1ac`.
- Header `NAICS17` and `INDEX ITEM DESCRIPTION`; 20,082 term rows.
- Of those, 19,723 map to one of the 1,016 EPA categories and are loaded; 359 map to codes the
  EPA file does not have and are dropped and counted. 1,014 of the 1,016 EPA categories have at
  least one term.

**What is not yet established.** The Census page's own usage statement (licence, citation
wording) has not been seen: the author took the file without a screenshot of the page. US
Census Bureau publications are US Government works, but that is the Bureau's general position and
not a statement read for this file. Updated 2026-12-21 (three Census documents were
supplied): see the notes below, the last of which sets the row's status.

**2026-12-21: a document was supplied, and it is not the one needed.** The author saved the Census
Bureau's "Terms of Service" (3 pages, `docs/Terms of Service.pdf`, git-ignored, page last revised
14 April 2026). It is the agreement for the Census Bureau **API** and applies to "content,
documentation, code and related materials made available through the API". This project does not
use the API: the index file was downloaded from the NAICS page. Its attribution wording (a notice
for services that use the API) is therefore not relied on here. It does point to the general
policies the file would fall under, "Website Policies and Notices"
(www.census.gov/about/policies.html); that page, or the usage statement on the NAICS page
itself, is what remains to be read. Row 20 stays "file read; the page's usage terms not yet seen".

**2026-12-21, later: "Policies and Notices" (3 pages, `docs/Policies and Notices.pdf`, git-ignored,
page last revised 24 February 2026) was supplied and read.** It is the Census Bureau's index of its
policies: privacy, FOIA, open government, scientific integrity, information quality, accessibility
and others, each a title, one sentence and a link. It states **no licence, copyright or reuse
terms** itself. The one relevant sentence is under "Citing our Data, Tools, Technical Documents
and Research": "The Census Bureau has no specific style recommendation for citing our website
information." So no required citation wording is established, and no restriction on use is stated
either, in any document read so far. The detail would sit on the linked pages (for example
`citation.html`, not saved) or on the NAICS page the file came from; neither has been read, and I
have not assumed what they say. Row 20 stays as it was.

**2026-12-21, last: "Citing our Data, Tools, Technical Documents and Research" (3 pages,
`docs/Citing our Data, Tools, Technical Documents and Research.pdf`, git-ignored, page last revised
24 February 2026) was supplied and read. This is the Census Bureau's own statement, and it sets the
row's status.** Its "Public-Use Statement" says:

- "Proper citation ensures that Census Bureau statistical products and research can be discovered,
  reused, replicated for verification, and credited for recognition to measure usage and impact."
  Reuse is expected.
- "Data users who create their own estimates using data from disseminated tables and other data
  should cite the Census Bureau as the source of the original data only. Conclusions drawn from any
  analysis of these data are the sole responsibility of the performing party."
- Suggested citation components for **data**: author (the U.S. Census Bureau where none is named),
  title, table or file name or number, vintage, persistent identifier if available, URL, date
  accessed. "Use the suggested citation if one is provided with the publication, data, code, or
  tool."

**How Carbon R stands.** The index terms are used as plain-language pointers to a category, and the
Census Bureau is the cited source of that original data. The citation used here: U.S. Census
Bureau, *2017 NAICS Index File* (`2017_NAICS_Index_File.xlsx`), vintage 2017, https://www.census.gov/naics/,
accessed 2026-12-17. Conclusions drawn from it (the suggested category and everything after it)
are Carbon R's and the user's, not the Census Bureau's; the product does not imply that the Bureau
endorses it.

**Limits of this reading.** It is the Bureau's general public-use statement for its data, not a
statement written for this file. It is not a named licence. The saved PDF shows the collapsed
section headings, not the example citations under them (for instance "Data Files and Geographic
Products from Census.gov"), so the exact example format was not seen. Whether the NAICS page the
file came from carries its own note: see the next paragraph. The status is therefore: **verified
from primary for the Bureau's public-use statement; the NAICS downloadable-files page seen top to
bottom, with no usage note on it.** No required
wording beyond citing the source was found, and no restriction on this use was stated. **2026-12-29: the NAICS page itself was looked at.** Two browser captures of
`census.gov/naics/?48967` ("Downloadable Files"; saved as
`data/raw/census_naics_downloadable_files_page_top_2026-12-29.png` and
`..._bottom_2026-12-29.png`, git-ignored; the footer reads "Last Revised: 12/29/2026") overlap and
together cover the page from the header to the footer. They show: the file lists by year (2022,
2017, 2012, 2007, 2002), among them "2017 NAICS Index File [XLSX, 498KB]"; the 2022 NAICS Manual,
Reference Files and Announcements boxes; a "Contact Us" block (naics@census.gov); a note on PDF and
Excel formats and on links to non-government sites; and the site footer (Information Quality, Data
Protection and Privacy Policy, and others). **No licence, copyright, usage or citation note appears
anywhere on the page.** (The local file is 509,235 bytes, which is 498KB in the page's rounding of
1,024-byte units; that is consistent with the page's file, not proof it is the same one.) A capture
of the 2017 sector page (`census.gov/naics/?58967?yearbck=2017`) shows no such note either. So
nothing on the NAICS pages adds to or restricts what the public-use statement says. What was not
read: any page behind the footer links.
The terms are classification labels, not numeric or regulatory values; nothing from
the file reaches a figure except by pointing at a category whose factor comes from section 18.

**Decisions recorded**

- Only the terms are embedded; they are held in `factor_category_index_terms` (migration 0013),
  which carries no factor value. The file is not committed (`data/raw/` is git-ignored).
- The author's own labels for some items were taken from this same index. The final held-out
  set records where each label came from (`label_source`) and results are reported for the two
  groups separately, so the matcher is not credited for finding answers in the source the answers
  were written from.

---

## Still to obtain

| Source | Needed for | Check on arrival |
|---|---|---|
| IFRS S2 | Reporting-requirement context | Access terms: local use only, never committed |


---

## 9. UK DESNZ fuel combustion factors — verified from primary

**Publication:** *UK Government GHG Conversion Factors for Company Reporting*, Department
for Energy Security and Net Zero. Two publication years are loaded: **2026** (published
11 June 2026, last updated 31 July 2026) and **2025**.

**Licence:** **Open Government Licence v3.0**, per the gov.uk publication page.

**Local copies** (git-ignored, never committed):

```
data/raw/desnz/ghg-conversion-factors-2026-full-set.xlsx
data/raw/desnz/ghg-conversion-factors-2025-full-set.xlsx
```

**Sheet:** `Fuels`. The sheet states its own scope in cell `B6` — **`Scope 1`** — and its
year in `F6`. Its guidance (`A8`), verbatim:

> Fuels conversion factors should be used for primary fuel sources combusted at a site or
> in an asset owned or controlled by the reporting organisation.

**Column:** `D`, headed **`kg CO2e`** — the total of CO2, CH4 and N2O. Columns E, F and G
break that total down, but each is *already expressed in CO2e* ("kg CO2e of CO2 per unit"),
so there is no kg-CO2 column to choose instead. Every row loaded here is therefore `CO2e`,
unlike EMA's grid factor, which is CO2 only.

**Values loaded** (all `verified = true`, `jurisdiction = 'UK'`, `scope = 1`,
`method = 'combustion'`, `gas_basis = 'CO2e'`):

| Category | Fuel row (column B) | Unit | Row | 2025 | 2026 |
|---|---|---|---|---|---|
| `fuel_lpg` | LPG | tonnes | 35 | 2939.36095 | 2939.36095 |
| `fuel_diesel` | Diesel (100% mineral diesel) | litres | 76 | 2.66155 | 2.66155 |
| `fuel_petrol` | Petrol (100% mineral petrol) | litres | 100 | 2.33984 | **2.35372** |

Only petrol per litre moved between the two publications, which is why both years are
loaded separately rather than one being treated as current.

**On precision.** The workbook stores IEEE-754 doubles, so cell `D35` reads
`2939.3609499999998` where DESNZ publishes `2939.36095`. The loader carries the published
5-decimal value and `make verify-desnz` re-reads the sheet and diffs against it; the
residue is of order 1e-13 and the check fails if it ever exceeds 1e-9.

**The unit string is composed, not quoted.** DESNZ splits across two cells what EMA put in
one: column D's header (`kg CO2e`) over column C's unit (`tonnes`, `litres`). Both tokens
are verbatim — including the plural denominators, which is why the stored units read
`kg CO2e / tonnes` rather than `per tonne`. The agent matches the string exactly, so it
reproduces the publisher rather than tidying it.

### Decisions recorded, with their reasons

**Gross vs net calorific value: not applicable to the rows loaded.** Each fuel is published
in four units — `tonnes`, `litres`, `kWh (Net CV)`, `kWh (Gross CV)` — and only the two kWh
rows carry a CV basis. The mass and volume rows have a single value each. No kWh row is
loaded, so no CV basis has to be chosen.

**`WTT- fuels` is not loaded.** Well-to-tank is upstream Scope 3. Loading it beside the
combustion factor would let a lookup return the wrong one.

**LPG is loaded per tonne only.** DESNZ publishes LPG in tonnes and litres and has **no
per-kg row**, while an LPG invoice is written in kg. The conversion kg → tonnes is
therefore an explicit, cited step inside `calculate_emissions`, shown in the derivation,
rather than a factor quietly restated per kg. The per-litre LPG row is deliberately *not*
loaded: nothing in this project measures LPG by volume, and an unused row is a row a
lookup can land on by mistake.

**100% mineral diesel and petrol, not the average biofuel blend. ⚠️ VERIFY.** DESNZ's own
guidance (cell `A12`, and the worked example at `A17`) tells forecourt purchasers to use
the average blend — but that is advice about *UK* forecourt fuel, which carries a mandated
biofuel content.

> No Singapore road-fuel biofuel blending mandate was found, and NEA has capped FAME
> content in pump petrol and diesel since 1 July 2019, so the mineral rows are the closer
> match for Singapore pump fuel.

**This is still a documented assumption, though it is now checked against the primary text
(29 Dec 2026).** Read from Singapore Statutes Online, the Environmental Protection and Management
(Vehicular Emissions) Regulations, "Current version as at 29 Dec 2026", 49 pages (saved as
`data/raw/sso_vehicular_emissions_regulations_2026-12-29.pdf`, git-ignored). Regulation 11A:
every vehicle driven in Singapore "must only use diesel or petrol that conforms to the standards
... specified in the Eighth Schedule"; 11B makes selling non-conforming fuel an offence.
**Eighth Schedule, Part 1 (diesel):** fatty acid methyl esters content, max 7 vol%; sulphur 10 ppm;
the FAME must meet BS EN 14214:2012 Table 1. **Part 2 (petrol):** oxygen content, max 3.7 wt%;
oxygenates (ethers of 5 or more carbons), max 22 vol%; methanol, max 3 vol%; manganese 0.002 g/L;
phosphorus 0. Both parts date from S 322/2019, in force 1 July 2019. NEA's release of 24 July 2018
(archived page) gives the same FAME, methanol and manganese caps. **What this establishes:** the
law sets **limits, not a requirement**. The 49 pages contain no word on a biofuel, ethanol,
biodiesel or blending obligation (the only hit for any of those is the methanol cap). **What it does
not establish:** which fuel is actually sold. Pump diesel may carry up to 7 vol% FAME, so "100%
mineral" is not proven; petrol's 3.7 wt% oxygen limit leaves room for an ethanol blend, and the
schedule never says whether one is sold. Only these regulations were read, not every Singapore
law, so "no mandate" is limited to them. A secondary model answer that also claimed an "E10
ceiling" and a renewable-diesel product at one retailer is a lead only: the 3.7% limit is in the
schedule, the E10 reading of it is that answer's own, and the product itself is now read, below. It is row 11 in
the table above and must not be presented as established.
Choosing the blend would additionally pull in DESNZ's `Outside of scopes` requirement to
report the biogenic portion separately — an obligation attached to a blend these documents
do not claim to contain.

**Opt-in renewable diesel exists (read from the publisher's pages, 29 Dec 2026).** Esso's own
product page (esso.com.sg, no page date shown) says Esso Renewable Diesel R20 "is made with
minimum 20% renewable content - hydrotreated vegetable oil (HVO) refined from waste oils", that
"The blend component for the renewable fuels is not made from fatty acid methyl ester (FAME)",
that it is "available at selected stations islandwide" with Synergy Diesel still sold, and that
"bulk delivery to your in-yard tank is also available" for commercial users. ExxonMobil's
newsroom (13 Jan 2025): "In Singapore, we are offering renewable diesel R20 at select Esso service
stations and to commercial customers." So a user can buy a diesel that is not the mineral row. The
diesel factor here does not describe it, and a bill that names R20 should not be calculated with
`fuel_diesel`. Not read: how many stations sell it now (the station network is changing hands).
Singapore Customs (page "last updated 26 October 2026") licenses companies that make "dutiable
petroleum products and biodiesel blends"; the page sets no blending requirement and does not
define a blend.

**How much the blend choice would matter (computed from the two workbooks, 29 Dec 2026).** DESNZ
also publishes "average biofuel blend" rows. Per litre, kg CO2e, total of the three gases:

| Fuel | Publication | 100% mineral (loaded) | Average blend | Blend lower by |
|---|---|---|---|---|
| Diesel | 2025 | 2.66155 | 2.57082 | 3.4% |
| Diesel | 2026 | 2.66155 | 2.58354 | 2.9% |
| Petrol | 2025 | 2.33984 | 2.06916 | 11.6% |
| Petrol | 2026 | 2.35372 | 2.07500 | 11.8% |

So if Singapore pump fuel carried the UK's average biofuel share, the mineral rows would overstate
by about 3% for diesel and about 12% for petrol. That is the size of the assumption, in the
direction of a higher figure. It is **not** an estimate for Singapore: the UK average share is
set by UK rules and was not read here, and what Singapore pump fuel contains is not established.
The blend rows also come with DESNZ's separate "outside of scopes" biogenic line. Not loaded.

**No back series.** A DESNZ publication is a standalone set for its own publication year,
not a history. The table therefore holds 2025–2026 and nothing earlier, and an activity
year of 2024 correctly returns `no_results` rather than a substituted figure. One synthetic
LPG invoice (`lpg_001`) has a 2024 supply period precisely so that path is exercised.

### Every DESNZ-sourced result is disclosed as non-Singapore

`jurisdiction = 'UK'` drives `FactorCitation.is_non_singapore`, which raises the
`non_singapore_factor` flag on every figure using one of these rows. The agent states it,
and the page renders the jurisdiction unconditionally.

---

## 11, 12, 13. Open assumptions in the Scope 1 documents

These shape the *synthetic documents*, not any emission factor, and none is presented as
fact anywhere in the repo.

| # | Assumption as used | Where | Cost if wrong |
|---|---|---|---|
| 11 | Singapore pump fuel is effectively unblended, so mineral DESNZ rows apply | `scripts/load_desnz_factors.py` | A real factor choice. Recorded as an assumption; see section 9 |
| 12 | Pump prices on a fuel-card statement are GST-exclusive, with GST as its own line | `synthgen/profiles.py`, `models/fuel_card_statement.py` | Money decoys only — **litres are unaffected either way, so no emissions figure moves** |
| 13 | 12.7 kg and 50 kg are plausible commercial cylinder sizes, priced per cylinder | `synthgen/profiles.py` | Realism of the invoice only; the cylinder arithmetic is tested regardless of the sizes |

The GST convention (12) is enforced by `FuelCardStatement`'s validator, so the generated
documents are at least internally consistent with the convention they state.

## 14. synthgen v1 quirk shapes — fictional, nothing claimed

Tier 2 Block 2 added credits for a prior period, account summaries with a balance brought
forward, GST-inclusive headlines, per-delivery LPG invoices, top-up deliveries, and price
lists and tariff plans that change by year. **None of these shapes was read from a real
Singapore document, and no claim is made that real bills look like this.** They exist to
put a specific reading trap on the page. Every price, rate, rebate and plan in
`synthgen/profiles.py` is fictional. Nothing here can move an emission factor; the
activities the traps guard are what the eval scores.


---

## 15. GST on a foreign-currency tax invoice — not claimed, VERIFY outstanding

Raised in Tier 2 Block 3, when the `usd_invoice` scenario pages were written.

Those pages are LPG invoices denominated in USD, priced from a separate fictional USD price
list rather than converted from the SGD list at any rate. Each charges GST at 9% **in USD**.

**Whether IRAS requires a tax invoice issued in a foreign currency to also state the GST
amount in SGD has not been checked against IRAS's own guidance.** The synthetic page
therefore makes no claim either way, and nothing in the repo asserts that its presentation
is correct.

The cost of being wrong is nil for every figure this project produces: the quirk changes
the currency of the money lines only. The cylinders, and so the kilograms, and so the
emissions, do not depend on it — and there is no FX conversion anywhere in Tier 2, so no
rate is applied to anything. It must still be read from IRAS before any claim is made that
the invoice layout is realistic.

Described, with what the page shows, in [QUIRKS.md](synthgen/QUIRKS.md) under `usd_invoice`.


## 21. OpenAI API pricing — read from the publisher's pages

Read on 29 Dec 2026 from the screenshots kept in git-ignored `data/raw/pricing/`
(`openai_pricing_text-models_standard_2026-12-29.png`,
`openai_pricing_text-embedding-3-small_2026-12-29.png`). Prices are USD per 1M tokens.

| Model | Input | Cached input | Output |
|---|---|---|---|
| `gpt-5.4-mini` (standard speed, short context) | $0.75 | $0.075 | $4.50 |
| `text-embedding-3-small` (batch price off) | $0.02 | n/a | n/a |

Prices change. A cost figure in the README says which date's prices it used, and Langfuse's own
price table is not used for any figure quoted (it is unverified here).
