"""The purchase-ledger eval: read the page, categorise the rows, total the Scope 3.

SUPERSEDED (2026-12-17): this script drives the previous matcher (`match_factor_category`,
auto-accept by confidence) through `Toolkit(match_category=...)`, which the redesign removed. It
produced the recorded dev, test and held-out ledger runs at the commits those files name, and
does not run against the current toolkit. The reading half is unchanged; the categorising and
total halves are rewritten for suggest-and-confirm in the redesign's eval.

    uv run python scripts/eval_ledgers.py --split dev            (or: make eval-ledgers)
    uv run python scripts/eval_ledgers.py --split test             once, after the label review

Three things are scored, in the order the product does them:

1. **Reading** - `extract_from_document` on each ledger PDF, against the generator's answer key
   (`data/generated/purchase_ledger/clean/ledger_NNN.json`): was the page classified as a
   ledger, was every row read, and was every field of every row exact (reference, date,
   description, currency, amount). Rows are joined to the key by their printed reference. The
   page's own totals are compared with the key's, and the number of rows read that the page
   does not hold (a total counted as a purchase, a heading) is reported.

2. **Categorising** - each row the model read goes through `match_spend_item`, the same toolkit
   method the agent calls, with the frozen thresholds. Its category is compared with the
   hand-labelled spend key (`data/evals/spend_items.json`, joined by item id).

3. **The total** - `calculate_emissions` over every row that matched, in one call, as the agent
   does. Compared with `T_key`: the total the hand-labelled key implies if EVERY categorisable
   item were read and matched to its label, computed here in plain Python from the key, the
   exact-SQL factor of each label and the same recorded exchange rate. The gap is then
   decomposed per item (put back, wrong category, not read), so a shortfall is explained
   rather than merely reported. Separately, the tool's total is recomputed from the inputs it
   returned (`T_check`); those two must be equal, which checks the arithmetic and not the
   matching.

Exchange rates are Frankfurter's historical reference rates and are cached on first use, with
the rate and its date stored in the run file, so a re-run needs no network and a reader can
re-derive every converted amount by hand.

What the run JSON holds: invented ledger rows, EPA category ids, similarities, the judge's
pick and confidence, rates and per-row figures. It holds no third-party text. Committed.

Local only: needs a database, an API key and poppler. CI does not run it.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from carbon_r.agent.session import create_session
from carbon_r.agent.tools import Toolkit
from carbon_r.agent.toolspec import CalculateArgs, CalculatePair, MatchSpendItemArgs
from carbon_r.config import PROJECT_ROOT, get_settings
from carbon_r.models.purchase_ledger import PurchaseLedger
from carbon_r.models.spend_key import SPEND_KEY_PATH, load_spend_key
from carbon_r.rag.embed import configured_model, openai_embedder
from carbon_r.rag.scoring import Cache, digest, file_sha256, git_state, n_of
from carbon_r.tools import factor_match
from carbon_r.tools.base import ToolResult, ok
from carbon_r.tools.currency import _http_get, convert_currency
from carbon_r.tools.extract import extract_from_document, pipeline_hash
from carbon_r.tools.factor_match import (
    EPA_FACTOR_YEAR,
    EPA_UNIT,
    judge_fingerprint,
    match_factor_category,
    openai_judge,
)
from carbon_r.tools.factors import lookup_emission_factor

RUNS_DIR = PROJECT_ROOT / "data" / "evals" / "runs"
LEDGER_DIR = PROJECT_ROOT / "data" / "generated" / "purchase_ledger" / "clean"
CACHE_ROOT = PROJECT_ROOT / "data" / "generated" / "eval_cache"
FIELDS = ("reference", "spent_on", "description", "currency", "amount")


# --- reading ----------------------------------------------------------------------------


def read_ledger(path: Path, cache: Cache) -> ToolResult:
    """The real extraction pipeline, cached by the PDF's bytes and the pipeline's own hash."""
    key = digest("ledger", file_sha256(path), pipeline_hash())
    cached = cache.get("extraction", key)
    if cached is None:
        cached = extract_from_document(path).model_dump(mode="json")
        cache.put("extraction", key, cached)
    return ToolResult.model_validate(cached)


def score_reading(ledger: PurchaseLedger, result: ToolResult) -> dict:
    """One ledger's reading against its answer key. Pure."""
    base = {"doc_id": ledger.doc_id, "layout_id": ledger.layout_id, "key_rows": len(ledger.rows)}
    if result.status != "ok" or result.data is None:
        return base | {
            "status": result.status,
            "classified_as_ledger": False,
            "rows_read": 0,
            "rows_found": 0,
            "rows_exact": 0,
            "extra_rows": 0,
            "field_errors": {f: 0 for f in FIELDS},
            "totals_match": False,
            "consistency_flags": None,
            "field_problems": None,
            "retried": False,
        }
    data = result.data
    read_rows = data["normalised"]["rows"]
    by_ref = {r["reference"]: r for r in read_rows if r.get("reference")}
    errors = {f: 0 for f in FIELDS}
    found = exact = 0
    for key_row in ledger.rows:
        got = by_ref.get(key_row.reference)
        if got is None:
            continue
        found += 1
        expected = {
            "reference": key_row.reference,
            "spent_on": key_row.date.isoformat(),
            "description": key_row.description,
            "currency": key_row.currency,
            "amount": str(key_row.amount),
        }
        wrong = [
            f
            for f in FIELDS
            if (Decimal(got[f]) != Decimal(expected[f]) if f == "amount" else got[f] != expected[f])
        ]
        for f in wrong:
            errors[f] += 1
        exact += not wrong
    key_refs = {r.reference for r in ledger.rows}
    printed = {c: Decimal(v) for c, v in data["normalised"]["printed_totals"].items()}
    return base | {
        "status": "ok",
        "classified_as_ledger": data["document_kind"] == "purchase_ledger",
        "rows_read": len(read_rows),
        "rows_found": found,
        "rows_exact": exact,
        "extra_rows": sum(1 for r in read_rows if r.get("reference") not in key_refs),
        "field_errors": errors,
        "totals_match": printed == ledger.currency_totals,
        "consistency_flags": len(data["consistency_flags"]),
        "field_problems": len(data["field_problems"]),
        "retried": data.get("retry") is not None,
    }


# --- categorising and totalling ---------------------------------------------------------


def cached_tools(cache: Cache, model: str, judge_model: str, usage: list[dict]):
    """The matching chain with embeddings, judgements and exchange rates cached.

    The cache keys are the ones `eval_spend.py` uses, so rows already judged in the matching
    eval cost nothing here, and a cached judgement is the one the product would have made.
    """
    embed_raw, judge_raw = openai_embedder(model, usage), openai_judge(usage)

    def embed(texts):
        (text,) = texts
        key = digest(model, text)
        vector = cache.get("embedding", key)
        if vector is None:
            (vector,) = embed_raw([text])
            cache.put("embedding", key, vector)
        return [vector]

    def judge(description, candidates):
        key = digest(
            judge_model, judge_fingerprint(), description, *(c.category for c in candidates)
        )
        cached = cache.get("judgement", key)
        if cached is None:
            choice = judge_raw(description, candidates)
            cache.put("judgement", key, choice.model_dump())
            return choice
        return factor_match.CategoryChoice.model_validate(cached)

    def get(url: str) -> tuple[int, str]:
        cached = cache.get("fx", digest(url))
        if cached is None:
            cached = list(_http_get(url))
            cache.put("fx", digest(url), cached)
        return cached[0], cached[1]

    def match(description: str, **_) -> ToolResult:
        return match_factor_category(description, embed=embed, judge=judge)

    def spend(description, amount, currency, spent_on, **_):
        from carbon_r.tools.spend import spend_activity

        return spend_activity(
            description,
            amount,
            currency,
            spent_on,
            convert=lambda a, f, t, on: convert_currency(a, f, t, on, get=get),
        )

    return match, spend, get


def e2e(ledgers: list[PurchaseLedger], readings: dict[str, ToolResult], tools) -> dict:
    """Rows read -> match_spend_item -> one calculate_emissions; and the key's own total."""
    match, spend, get = tools
    key = load_spend_key()
    items = key.by_id()
    ref_to_item = {r.reference: r.item_id for d in ledgers for r in d.rows}

    session = create_session()
    toolkit = Toolkit(
        session,
        match_category=match,
        spend=spend,
        log_spend=lambda *a, **k: ok(None, "not logged in an eval"),
    )

    rows: list[dict] = []
    pairs: list[CalculatePair] = []
    read_item_ids: set[str] = set()
    for ledger in ledgers:
        result = readings[ledger.doc_id]
        if result.status != "ok" or result.data is None:
            continue
        for read in result.data["normalised"]["rows"]:
            item_id = ref_to_item.get(read.get("reference"))
            item = items.get(item_id) if item_id else None
            outcome = toolkit.match_spend_item(
                MatchSpendItemArgs(
                    description=read["description"],
                    amount=read["amount"],
                    currency=read["currency"],
                    spent_on=read["spent_on"],
                )
            )
            row = {
                "item_id": item_id,
                "description": read["description"],
                "label": item.category if item else None,
                "alt_labels": sorted(item.acceptable_categories - {item.category}) if item else [],
                "status": outcome.status,
            }
            if item_id:
                read_item_ids.add(item_id)
            if outcome.status == "ok":
                d = outcome.data
                chosen = d["chosen_category"]
                row |= {
                    "chosen": chosen,
                    "confidence": d["confidence"],
                    "outcome": (
                        "exact"
                        if chosen == row["label"]
                        else "acceptable"
                        if chosen in row["alt_labels"]
                        else "wrong"
                    ),
                    "amount_usd": d["amount_usd"],
                    "fx_rate": d["fx"]["rate"],
                    "fx_rate_date": d["fx"]["rate_date"],
                    "factor": d["factor"],
                }
                pairs.append(
                    CalculatePair(activity_ref=d["activity_ref"], factor_ref=d["factor_ref"])
                )
            else:
                row |= {
                    "outcome": "put_back",
                    "refusal_level": (outcome.data or {}).get("refusal_level"),
                }
            rows.append(row)

    chain = toolkit.calculate_emissions(CalculateArgs(pairs=pairs)) if pairs else None
    chain_total = Decimal(chain.data["kg_co2e_exact"]) if chain and chain.data else Decimal(0)
    # The tool's total recomputed from the inputs it itself returned.
    check_total = sum(
        (
            Decimal(line["activity"]["amount"]) * Decimal(line["factor"]["factor"])
            for line in (chain.data["lines"] if chain and chain.data else [])
        ),
        Decimal(0),
    )

    # T_key: every categorisable item at its labelled category, in plain Python.
    key_lines: dict[str, Decimal] = {}
    for ledger in ledgers:
        for lrow in ledger.rows:
            item = items[lrow.item_id]
            if not item.categorisable:
                continue
            factor = lookup_emission_factor(item.category, EPA_UNIT, EPA_FACTOR_YEAR)
            if factor.status != "ok":
                raise RuntimeError(f"No factor for the label {item.category}: {factor.message}")
            converted = convert_currency(item.amount, item.currency, "USD", item.spent_on, get=get)
            key_lines[item.id] = Decimal(converted.data["converted_amount"]) * Decimal(
                factor.data["factor"]["factor"]
            )
    key_total = sum(key_lines.values(), Decimal(0))

    # Per-item contribution to the gap: what the chain counted minus what the key counts.
    chain_lines = {}
    if chain and chain.data:
        for row, line in zip(
            [r for r in rows if r["status"] == "ok"], chain.data["lines"], strict=True
        ):
            chain_lines[row["item_id"]] = Decimal(line["kg_co2e_exact"])
    gap = {
        item_id: str(chain_lines.get(item_id, Decimal(0)) - key_lines.get(item_id, Decimal(0)))
        for item_id in sorted(set(chain_lines) | set(key_lines))
        if chain_lines.get(item_id, Decimal(0)) != key_lines.get(item_id, Decimal(0))
    }
    for row in rows:
        row["kg_co2e_exact"] = (
            str(chain_lines[row["item_id"]]) if row["item_id"] in chain_lines else None
        )
        row["kg_co2e_key"] = str(key_lines[row["item_id"]]) if row["item_id"] in key_lines else None

    not_read = sorted(
        i.id for d in ledgers for r in d.rows if (i := items[r.item_id]).id not in read_item_ids
    )
    categorisable = [r for r in rows if r["label"] is not None]
    return {
        "rows": rows,
        "not_read": not_read,
        "categorisable_rows_read": len(categorisable),
        "exact": sum(r["outcome"] == "exact" for r in categorisable),
        "acceptable": sum(r["outcome"] == "acceptable" for r in categorisable),
        "wrong": sum(r["outcome"] == "wrong" for r in categorisable),
        "put_back": sum(r["outcome"] == "put_back" for r in categorisable),
        "vague_rows_read": sum(r["label"] is None for r in rows),
        "vague_put_back": sum(r["label"] is None and r["outcome"] == "put_back" for r in rows),
        "vague_matched": sum(r["label"] is None and r["outcome"] != "put_back" for r in rows),
        "matched_rows": len(pairs),
        "chain_total_kg_co2e_exact": str(chain_total),
        "chain_total_kg_co2e": chain.data["kg_co2e"] if chain and chain.data else "0",
        "check_total_kg_co2e_exact": str(check_total),
        "arithmetic_agrees": chain_total == check_total,
        "key_total_kg_co2e_exact": str(key_total),
        "gap_kg_co2e": str(chain_total - key_total),
        "gap_by_item_kg_co2e": gap,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("dev", "test", "holdout"), required=True)
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args(argv)

    if not factor_match.THRESHOLDS_FROZEN:
        print("The matching thresholds are still provisional. Freeze them from dev first.")
        return 1

    if reason := factor_match.split_gate(args.split):
        print(reason)
        return 1

    ledgers = [
        PurchaseLedger.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(LEDGER_DIR.glob("ledger_*.json"))
    ]
    ledgers = [d for d in ledgers if d.split == args.split]
    if not ledgers:
        print("No ledgers found. Run `make ledgers`.")
        return 1

    model, judge_model = configured_model(), get_settings().openai_model
    usage: list[dict] = []
    readings = {
        d.doc_id: read_ledger(
            LEDGER_DIR / f"{d.doc_id}.pdf", Cache(CACHE_ROOT / "ledger", not args.no_cache)
        )
        for d in ledgers
    }
    scores = [score_reading(d, readings[d.doc_id]) for d in ledgers]

    tools = cached_tools(Cache(CACHE_ROOT / "spend", not args.no_cache), model, judge_model, usage)
    outcome = e2e(ledgers, readings, tools)

    git = git_state()
    dirty = " (DIRTY TREE - not a clean measurement)" if git["dirty"] else ""
    total_rows = sum(s["key_rows"] for s in scores)
    print(
        f"ledger eval, split {args.split}: {len(ledgers)} ledgers, {total_rows} rows; commit "
        f"{git['commit'][:7]}{dirty}\n  extraction model {judge_model}; pipeline "
        f"{pipeline_hash()}; thresholds frozen: {factor_match.THRESHOLDS_FROZEN}"
    )
    print("\nreading:")
    for s in scores:
        print(
            f"  {s['doc_id']} {s['layout_id']}: ledger {s['classified_as_ledger']}, rows found "
            f"{n_of(s['rows_found'], s['key_rows'])}, exact "
            f"{n_of(s['rows_exact'], s['key_rows'])}, "
            f"extra {s['extra_rows']}, totals match {s['totals_match']}, field errors "
            f"{ {k: v for k, v in s['field_errors'].items() if v} or 'none' }, "
            f"flags {s['consistency_flags']}, problems {s['field_problems']}, "
            f"retried {s['retried']}"
        )
    print(
        f"  all: classified {sum(s['classified_as_ledger'] for s in scores)} of {len(scores)}, "
        f"rows exact {n_of(sum(s['rows_exact'] for s in scores), total_rows)}"
    )
    c = outcome["categorisable_rows_read"]
    print(
        f"\ncategorising (frozen thresholds), {c} categorisable rows read: exact "
        f"{outcome['exact']}, acceptable {outcome['acceptable']}, wrong {outcome['wrong']}, "
        f"put back {outcome['put_back']}; vague rows read {outcome['vague_rows_read']}: put back "
        f"{outcome['vague_put_back']}, wrongly matched {outcome['vague_matched']}; "
        f"not read at all {len(outcome['not_read'])}"
    )
    print(
        f"\ntotal: chain {outcome['chain_total_kg_co2e']} kg CO2e from {outcome['matched_rows']} "
        f"matched rows; T_key {Decimal(outcome['key_total_kg_co2e_exact']):.2f} kg CO2e; gap "
        f"{Decimal(outcome['gap_kg_co2e']):.2f}; arithmetic agrees with the recomputation: "
        f"{outcome['arithmetic_agrees']}"
    )
    for item_id, delta in outcome["gap_by_item_kg_co2e"].items():
        row = next((r for r in outcome["rows"] if r["item_id"] == item_id), None)
        why = row["outcome"] if row else "not read"
        print(
            f"    {item_id} {why:10} {Decimal(delta):>12.2f} kg  "
            f"{row['description'] if row else ''}"
        )

    out = {
        "eval": "purchase_ledger",
        "split": args.split,
        "run_at": datetime.now(UTC).isoformat(),
        "git": git,
        "key_sha256": file_sha256(SPEND_KEY_PATH),
        "ledger_sha256": {d.doc_id: file_sha256(LEDGER_DIR / f"{d.doc_id}.pdf") for d in ledgers},
        "extraction_model": judge_model,
        "embedding_model": model,
        "pipeline_hash": pipeline_hash(),
        "judge_fingerprint": judge_fingerprint(),
        "thresholds": {
            "floor": factor_match.RETRIEVAL_FLOOR,
            "confidence": factor_match.CONFIDENCE_THRESHOLD,
            "top_k": factor_match.TOP_K,
            "frozen": factor_match.THRESHOLDS_FROZEN,
        },
        "reading": scores,
        "end_to_end": outcome,
        "usage": usage,
    }
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"ledger_{args.split}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nrun written to {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
