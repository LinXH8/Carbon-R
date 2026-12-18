"""The ledger total under suggest-and-confirm, with a scripted user standing in for a person.

    uv run python scripts/eval_ledger_total.py        (or: make eval-ledger-total)

The rules, the two simulated users and the tolerance were fixed and committed before this script
was written (docs/blocks/TIER3_BLOCK2.md, "Ledger total under suggest-and-confirm: rules fixed
before the run"). Three behaviours are scored on the same 15 ledgers against `T_key`, the total the
hand-labelled key implies (every categorisable row at its labelled category, in plain Python from
the exact-SQL factor and the recorded exchange rate):

    old matcher    the recorded runs, no rerun: what the previous matcher counted on its own
    perfect user   confirms the key's code if it was suggested, else an accepted alternate, else
                   declines. An UPPER bound.
    lazy user      confirms the pre-selected default, always; no default means unconfirmed. A LOWER
                   bound.

Per ledger a total `T` passes if it is within 15% of `T_key`, either side. Also reported: the share
of the true kg reached (sum T over sum T_key) and what happened to every row that was not counted
correctly. No pass bar: a description of three behaviours, whatever it shows.

The scripted user reads the key only to choose among what was suggested. Nothing it does is fed
back to the matcher. Both results are simulated and say nothing about how people behave.

Rows go through the real two-step `match_spend_item` (suggest, then confirm), the rows' kg come
from `calculate_emissions`, and the arithmetic is never the model's. Embeddings, rankings and
exchange rates are cached under the same keys as `eval_suggest.py`, so a ranking already made for
that description is the one used here.

Local only: needs a database, an API key and poppler. CI does not run it.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from decimal import Decimal

from carbon_r.agent.session import create_session
from carbon_r.agent.tools import Toolkit
from carbon_r.agent.toolspec import CalculateArgs, CalculatePair, MatchSpendItemArgs
from carbon_r.config import PROJECT_ROOT, get_settings
from carbon_r.models.purchase_ledger import PurchaseLedger
from carbon_r.models.spend_key import SPEND_KEY_PATH, SpendItem, load_spend_key
from carbon_r.rag.embed import configured_model, openai_embedder
from carbon_r.rag.scoring import Cache, digest, file_sha256, git_state, n_of
from carbon_r.tools import factor_suggest
from carbon_r.tools.base import ToolResult, ok
from carbon_r.tools.currency import _http_get, convert_currency
from carbon_r.tools.extract import pipeline_hash
from carbon_r.tools.factor_suggest import (
    EPA_FACTOR_YEAR,
    EPA_UNIT,
    CategoryRanking,
    judge_fingerprint,
    openai_ranker,
    suggest_factor_categories,
)
from carbon_r.tools.factors import lookup_emission_factor
from eval_ledgers import CACHE_ROOT, LEDGER_DIR, RUNS_DIR, read_ledger

TOLERANCE = Decimal("0.15")
OLD_RUNS = {
    "dev": "ledger_dev_20261216T100150Z.json",
    "test": "ledger_test_20261216T103421Z.json",
    "holdout": "ledger_holdout_20261216T173747Z.json",
}

# --- pure: users, cases, scoring ----------------------------------------------------------

Policy = Callable[[dict, SpendItem | None], str | None]


def perfect_user(shown: dict, item: SpendItem | None) -> str | None:
    """The key's main code if it was suggested, else an accepted alternate, else nothing."""
    if item is None or not item.categorisable:
        return None
    suggested = [s["category"] for s in shown.get("suggestions", [])]
    if item.category in suggested:
        return item.category
    return next((c for c in suggested if c in item.acceptable_categories), None)


def lazy_user(shown: dict, item: SpendItem | None) -> str | None:
    """The pre-selected default, whatever it is. No default, no confirmation."""
    return shown.get("default")


def case_of(item: SpendItem | None, shown: dict, confirmed: str | None) -> str:
    """Why a row did or did not count correctly. Pure.

    exact / acceptable   the key's code, or an alternate it accepts
    wrong_category       confirmed, and not an accepted code
    none_row_counted     the key has no category for this row, and a total counted it anyway
    none_row_left_out    the key has no category, and nothing was counted (correct)
    not_offered          the user declined: no accepted code was among the suggestions
    no_default           nothing was confirmed because the matcher pre-selected no default
    not_in_key           a row read that is not one of the ledger's key rows
    """
    if item is None:
        return "not_in_key" if confirmed else "not_in_key_left_out"
    if not item.categorisable:
        return "none_row_counted" if confirmed else "none_row_left_out"
    if confirmed is None:
        suggested = [s["category"] for s in shown.get("suggestions", [])]
        return "no_default" if shown.get("default") is None and suggested else "not_offered"
    if confirmed == item.category:
        return "exact"
    return "acceptable" if confirmed in item.acceptable_categories else "wrong_category"


def within_tolerance(total: Decimal, key_total: Decimal, tolerance: Decimal = TOLERANCE) -> bool:
    """Two-sided: an overshoot fails as an undershoot does. A zero key total is never scored."""
    if key_total <= 0:
        raise ValueError("A ledger with no categorisable row has no total to be within.")
    return abs(total - key_total) <= tolerance * key_total


def summarise(per_ledger: Sequence[dict]) -> dict:
    """Pooled share of the true kg, and ledgers within tolerance, overall and by split. Pure."""

    def block(rows: Sequence[dict]) -> dict:
        t = sum((Decimal(r["total_kg"]) for r in rows), Decimal(0))
        k = sum((Decimal(r["key_total_kg"]) for r in rows), Decimal(0))
        return {
            "ledgers": len(rows),
            "within_tolerance": sum(r["within_tolerance"] for r in rows),
            "total_kg": str(t),
            "key_total_kg": str(k),
            "share_of_true_kg": round(float(t / k), 4) if k else None,
        }

    splits = sorted({r["split"] for r in per_ledger})
    return {"all": block(per_ledger)} | {
        s: block([r for r in per_ledger if r["split"] == s]) for s in splits
    }


# --- the old matcher, from its recorded runs ----------------------------------------------


def old_matcher_totals(ledgers: Sequence[PurchaseLedger]) -> tuple[dict[str, Decimal], dict]:
    """Per-ledger kg the previous matcher counted, from the recorded run files. No rerun.

    Returns the totals and a record of what was checked: the PDFs' hashes against the ones the
    run recorded, and whether the key it was scored against is the key now in the repository.
    """
    item_to_ledger = {r.item_id: d.doc_id for d in ledgers for r in d.rows}
    totals = {d.doc_id: Decimal(0) for d in ledgers}
    checked: dict = {"runs": {}, "ledger_pdfs_match": True, "key_unchanged": True}
    for split, name in OLD_RUNS.items():
        run = json.loads((RUNS_DIR / name).read_text(encoding="utf-8"))
        same_pdfs = all(
            file_sha256(LEDGER_DIR / f"{doc}.pdf") == sha
            for doc, sha in run["ledger_sha256"].items()
        )
        same_key = run["key_sha256"] == file_sha256(SPEND_KEY_PATH)
        checked["runs"][split] = {
            "file": name,
            "commit": run["git"]["commit"],
            "ledger_pdfs_match": same_pdfs,
            "key_unchanged": same_key,
        }
        checked["ledger_pdfs_match"] &= same_pdfs
        checked["key_unchanged"] &= same_key
        for row in run["end_to_end"]["rows"]:
            if row.get("kg_co2e_exact") is not None and row["item_id"] in item_to_ledger:
                totals[item_to_ledger[row["item_id"]]] += Decimal(row["kg_co2e_exact"])
    return totals, checked


# --- the new matcher, with a scripted user -------------------------------------------------


def cached_chain(cache: Cache, model: str, judge_model: str, usage: list[dict]):
    """Suggest and spend with embeddings, rankings and exchange rates cached (as eval_suggest)."""
    embed_raw, rank_raw = openai_embedder(model, usage), openai_ranker(usage)

    def embed(texts):
        (text,) = texts
        key = digest(model, text)
        vector = cache.get("embedding", key)
        if vector is None:
            (vector,) = embed_raw([text])
            cache.put("embedding", key, vector)
        return [vector]

    def rank(description, candidates):
        key = digest(
            judge_model,
            judge_fingerprint(),
            description,
            *(f"{c.category}|{c.matched_term}" for c in candidates),
        )
        cached = cache.get("ranking", key)
        if cached is None:
            ranking = rank_raw(description, candidates)
            cache.put("ranking", key, ranking.model_dump())
            return ranking
        return CategoryRanking.model_validate(cached)

    def get(url: str) -> tuple[int, str]:
        cached = cache.get("fx", digest(url))
        if cached is None:
            cached = list(_http_get(url))
            cache.put("fx", digest(url), cached)
        return cached[0], cached[1]

    def suggest(description: str, **_) -> ToolResult:
        return suggest_factor_categories(description, embed=embed, rank=rank)

    def spend(description, amount, currency, spent_on, **_):
        from carbon_r.tools.spend import spend_activity

        return spend_activity(
            description,
            amount,
            currency,
            spent_on,
            convert=lambda a, f, t, on: convert_currency(a, f, t, on, get=get),
        )

    return suggest, spend, get


def key_totals(ledgers: Sequence[PurchaseLedger], items: dict[str, SpendItem], get) -> dict:
    """`T_key` per ledger, and per item, in plain Python."""
    per_item: dict[str, Decimal] = {}
    per_ledger = {d.doc_id: Decimal(0) for d in ledgers}
    for ledger in ledgers:
        for row in ledger.rows:
            item = items[row.item_id]
            if not item.categorisable:
                continue
            factor = lookup_emission_factor(item.category, EPA_UNIT, EPA_FACTOR_YEAR)
            if factor.status != "ok":
                raise RuntimeError(f"No factor for the label {item.category}: {factor.message}")
            usd = convert_currency(item.amount, item.currency, "USD", item.spent_on, get=get)
            per_item[item.id] = Decimal(usd.data["converted_amount"]) * Decimal(
                factor.data["factor"]["factor"]
            )
            per_ledger[ledger.doc_id] += per_item[item.id]
    return {"per_item": per_item, "per_ledger": per_ledger}


def run_user(
    name: str,
    policy: Policy,
    ledgers: Sequence[PurchaseLedger],
    readings: dict[str, ToolResult],
    items: dict[str, SpendItem],
    tools,
) -> dict:
    """Every ledger's rows through suggest, the scripted user, confirm, and one calculation."""
    suggest, spend, _ = tools
    session = create_session()
    toolkit = Toolkit(
        session,
        suggest=suggest,
        spend=spend,
        log_spend=lambda *a, **k: ok(None, "not logged in an eval"),
    )
    ref_to_item = {r.reference: r.item_id for d in ledgers for r in d.rows}
    rows: list[dict] = []
    totals: dict[str, dict] = {}

    for ledger in ledgers:
        result = readings[ledger.doc_id]
        pairs: list[CalculatePair] = []
        counted: list[dict] = []
        read_items: set[str] = set()
        read_rows = result.data["normalised"]["rows"] if result.status == "ok" else []
        for read in read_rows:
            item_id = ref_to_item.get(read.get("reference"))
            item = items.get(item_id) if item_id else None
            args = MatchSpendItemArgs(
                description=read["description"],
                amount=read["amount"],
                currency=read["currency"],
                spent_on=read["spent_on"],
            )
            shown = toolkit.match_spend_item(args)
            if shown.status == "error" or shown.data is None:
                raise RuntimeError(f"{ledger.doc_id} {read['description']!r}: {shown.message}")
            data = shown.data
            choice = policy(data, item)
            outcome = None
            if choice is not None:
                outcome = toolkit.match_spend_item(
                    args.model_copy(update={"confirmed_category": choice})
                )
                if outcome.status != "ok" or outcome.data is None:
                    raise RuntimeError(
                        f"{ledger.doc_id} {read['description']!r}: confirm {choice} refused: "
                        f"{outcome.message}"
                    )
                pairs.append(
                    CalculatePair(
                        activity_ref=outcome.data["activity_ref"],
                        factor_ref=outcome.data["factor_ref"],
                    )
                )
            if item_id:
                read_items.add(item_id)
            row = {
                "doc_id": ledger.doc_id,
                "item_id": item_id,
                "description": read["description"],
                "label": item.category if item else None,
                "alt_labels": sorted(item.acceptable_categories - {item.category}) if item else [],
                "suggested": [s["category"] for s in data.get("suggestions", [])],
                "default": data.get("default"),
                "needs_to_know": data.get("needs_to_know"),
                "confirmed": choice,
                "case": case_of(item, data, choice),
            }
            rows.append(row)
            if choice is not None:
                counted.append(row)

        chain = toolkit.calculate_emissions(CalculateArgs(pairs=pairs)) if pairs else None
        total = Decimal(chain.data["kg_co2e_exact"]) if chain and chain.data else Decimal(0)
        lines = chain.data["lines"] if chain and chain.data else []
        for row, line in zip(counted, lines, strict=True):
            row["kg_co2e_exact"] = line["kg_co2e_exact"]
        totals[ledger.doc_id] = {
            "total": total,
            "not_read": sorted(r.item_id for r in ledger.rows if r.item_id not in read_items),
        }
    return {"user": name, "rows": rows, "ledgers": totals}


def score_ledgers(
    ledgers: Sequence[PurchaseLedger], totals: dict[str, Decimal], t_key: dict[str, Decimal]
) -> list[dict]:
    return [
        {
            "doc_id": d.doc_id,
            "split": d.split,
            "total_kg": str(totals[d.doc_id]),
            "key_total_kg": str(t_key[d.doc_id]),
            "ratio": round(float(totals[d.doc_id] / t_key[d.doc_id]), 4),
            "within_tolerance": within_tolerance(totals[d.doc_id], t_key[d.doc_id]),
        }
        for d in ledgers
    ]


def show(name: str, per_ledger: list[dict]) -> None:
    s = summarise(per_ledger)
    print(f"\n{name}")
    for r in per_ledger:
        mark = "within" if r["within_tolerance"] else "OUTSIDE"
        print(
            f"  {r['doc_id']} ({r['split']:7}) {Decimal(r['total_kg']):>11.2f} of "
            f"{Decimal(r['key_total_kg']):>11.2f} kg  {r['ratio']:>6.1%}  {mark}"
        )
    for key, b in s.items():
        print(
            f"  {key:8} within +-{TOLERANCE:.0%}: {n_of(b['within_tolerance'], b['ledgers'])}; "
            f"share of true kg {b['share_of_true_kg']:.1%} "
            f"({Decimal(b['total_kg']):.1f} of {Decimal(b['key_total_kg']):.1f})"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args(argv)

    if not factor_suggest.SUGGESTION_DESIGN_FROZEN:
        print("The suggestion design is not frozen; this eval describes the frozen design.")
        return 1

    items = load_spend_key().by_id()
    ledgers = [
        PurchaseLedger.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(LEDGER_DIR.glob("ledger_*.json"))
    ]
    ledgers = [d for d in ledgers if d.split in OLD_RUNS]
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
    tools = cached_chain(Cache(CACHE_ROOT / "spend", not args.no_cache), model, judge_model, usage)
    t_key = key_totals(ledgers, items, tools[2])

    old_totals, old_check = old_matcher_totals(ledgers)
    runs = {
        "perfect user": run_user("perfect", perfect_user, ledgers, readings, items, tools),
        "lazy user": run_user("lazy", lazy_user, ledgers, readings, items, tools),
    }

    scored = {"old matcher": score_ledgers(ledgers, old_totals, t_key["per_ledger"])} | {
        name: score_ledgers(
            ledgers, {k: v["total"] for k, v in run["ledgers"].items()}, t_key["per_ledger"]
        )
        for name, run in runs.items()
    }

    git = git_state()
    dirty = " (DIRTY TREE - not a clean measurement)" if git["dirty"] else ""
    print(
        f"ledger total, {len(ledgers)} ledgers; commit {git['commit'][:7]}{dirty}; pipeline "
        f"{pipeline_hash()}; ranker {judge_model}, fingerprint {judge_fingerprint()}"
    )
    print(
        f"old runs: PDFs match {old_check['ledger_pdfs_match']}; key unchanged since "
        f"{old_check['key_unchanged']} (the label review and the final set changed it)"
    )
    for name, per_ledger in scored.items():
        show(
            name + (" (recorded runs, no rerun)" if name == "old matcher" else " (simulated)"),
            per_ledger,
        )

    print("\nwhat happened to each row:")
    for name, run in runs.items():
        counts: dict[str, int] = {}
        for r in run["rows"]:
            counts[r["case"]] = counts.get(r["case"], 0) + 1
        print(f"  {name}: {dict(sorted(counts.items()))}")
        not_read = [i for v in run["ledgers"].values() for i in v["not_read"]]
        print(f"    key rows not read: {len(not_read)} {not_read or ''}")

    out = {
        "eval": "ledger_total_suggest_and_confirm",
        "run_at": datetime.now(UTC).isoformat(),
        "git": git,
        "tolerance": str(TOLERANCE),
        "key_sha256": file_sha256(SPEND_KEY_PATH),
        "ledger_sha256": {d.doc_id: file_sha256(LEDGER_DIR / f"{d.doc_id}.pdf") for d in ledgers},
        "pipeline_hash": pipeline_hash(),
        "extraction_model": judge_model,
        "embedding_model": model,
        "judge_fingerprint": judge_fingerprint(),
        "old_matcher_check": old_check,
        "summary": {name: summarise(p) for name, p in scored.items()},
        "per_ledger": scored,
        "users": {
            name: {
                "rows": run["rows"],
                "not_read": {k: v["not_read"] for k, v in run["ledgers"].items()},
            }
            for name, run in runs.items()
        },
        "usage": usage,
    }
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"ledger_total_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nrun written to {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
