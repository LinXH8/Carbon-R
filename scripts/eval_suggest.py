"""The suggest-and-confirm eval: are the right categories put in front of the user?

    uv run python scripts/eval_suggest.py --split seen        (or: make eval-suggest)   develop
    uv run python scripts/eval_suggest.py --split final       once, after the design is frozen

What the matcher now does is suggest, so that is what is scored, against the hand-labelled key
(`data/evals/spend_items.json`, rule 4: labelled by the author, never from model output). The
criteria were fixed and committed before this script was written (docs/blocks/TIER3_BLOCK2.md,
"Redesign: suggest, ask, confirm"):

    M1  suggestion coverage   categorisable items with an accepted code among the 3 suggestions
        shown. Success needs 85% or more.
    M2  default correct       among items where a default is pre-selected, the share whose default
        is an accepted code. Reported; 75% or more calls the default good. (Also reported: how
        many categorisable items get a default at all, since asking more often lowers coverage of
        defaults but not of M1.)
    M3  vague items asked     items labelled NONE where the tool asks what it needs to know (a
        question, or nothing fitting) and pre-selects NO default. Success needs 80% or more.
    M4  no silent match       not scored here: tests assert no item reaches a total unconfirmed.

The design succeeds if M1 and M3 are met. Everything is also reported by `label_source` (labels the
author found in the Census index vs their own reading), because the matcher now searches that
index: the `own` group is the fair test. For items labelled before that field existed, the nearest
record is whether the note cites the index.

"What a person would add": a total if the user picks the key's code whenever it is among the 3
suggestions, kg-weighted over all categorisable items. It is an UPPER BOUND, since it assumes the
person chooses correctly, and it says nothing about human behaviour. Frankfurter rates are cached.

Raw outputs (candidates, the judge's ranking) are stored per item, so scoring can be redone without
a model call. `--split final` refuses to run until `SUGGESTION_DESIGN_FROZEN` is True.

Local only: needs the embedded categories and index terms, a database and an API key.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from carbon_r.config import PROJECT_ROOT, get_settings
from carbon_r.models.spend_key import SPEND_KEY_PATH, SpendItem, load_spend_key
from carbon_r.rag.embed import configured_model, openai_embedder
from carbon_r.rag.scoring import Cache, digest, file_sha256, git_state, n_of
from carbon_r.tools import factor_suggest
from carbon_r.tools.currency import _http_get, convert_currency
from carbon_r.tools.factor_suggest import (
    EPA_FACTOR_YEAR,
    EPA_UNIT,
    CategoryRanking,
    _suggest,
    judge_fingerprint,
    openai_ranker,
    retrieve,
)
from carbon_r.tools.factors import lookup_emission_factor

RUNS_DIR = PROJECT_ROOT / "data" / "evals" / "runs"
CACHE_DIR = PROJECT_ROOT / "data" / "generated" / "eval_cache" / "spend"
M1_TARGET, M2_TARGET, M3_TARGET = 0.85, 0.75, 0.80


def collect(
    item: SpendItem, *, embed, rank, cache: Cache, model: str, judge_model: str, k: int
) -> dict:
    """The raw outputs for one item: candidates, the judge's ranking, and what is shown."""
    key = digest(model, item.description)
    vector = cache.get("embedding", key)
    if vector is None:
        (vector,) = embed([item.description])
        cache.put("embedding", key, vector)
    candidates = retrieve(item.description, k=k, embed=lambda _: [vector])

    rkey = digest(
        judge_model,
        judge_fingerprint(),
        item.description,
        *(f"{c.category}|{c.matched_term}" for c in candidates),
    )
    cached = cache.get("ranking", rkey)
    if cached is None:
        ranking = rank(item.description, candidates)
        cache.put("ranking", rkey, ranking.model_dump())
    else:
        ranking = CategoryRanking.model_validate(cached)

    shown = _suggest(item.description, candidates, ranking).data
    return {
        "id": item.id,
        "split": item.split,
        "description": item.description,
        "label": item.category,
        "alt_labels": sorted(item.acceptable_categories - {item.category}),
        "label_source": item.label_source,
        "note_cites_index": "index" in item.note.lower(),
        "amount": str(item.amount),
        "currency": item.currency,
        "spent_on": item.spent_on.isoformat(),
        "candidates": [
            {"category": c.category, "matched_term": c.matched_term, "similarity": c.similarity}
            for c in candidates
        ],
        "suggested": [s["category"] for s in shown["suggestions"]],
        "default": shown["default"],
        "needs_to_know": shown["needs_to_know"],
        "judge_reasoning": ranking.reasoning,
    }


def accepted(row: dict) -> set[str]:
    return {row["label"], *row["alt_labels"]} if row["label"] else set()


def score(rows: list[dict]) -> dict:
    """M1 to M3 for any set of rows. Pure."""
    cat = [r for r in rows if r["label"]]
    vague = [r for r in rows if not r["label"]]
    covered = [r for r in cat if accepted(r) & set(r["suggested"])]
    with_default = [r for r in cat if r["default"]]
    default_right = [r for r in with_default if r["default"] in accepted(r)]
    first_right = [r for r in cat if r["suggested"] and r["suggested"][0] in accepted(r)]
    asked = [r for r in vague if r["default"] is None]
    in_top10 = [r for r in cat if accepted(r) & {c["category"] for c in r["candidates"]}]

    def share(n: int, d: int) -> float | None:
        return round(n / d, 4) if d else None

    return {
        "categorisable": len(cat),
        "vague": len(vague),
        "m1_covered": len(covered),
        "m1": share(len(covered), len(cat)),
        "first_suggestion_accepted": len(first_right),
        "items_with_default": len(with_default),
        "m2_default_right": len(default_right),
        "m2": share(len(default_right), len(with_default)),
        "m3_asked": len(asked),
        "m3": share(len(asked), len(vague)),
        "candidates_hold_an_accepted_code": len(in_top10),
        "categorisable_asked_a_question": sum(1 for r in cat if r["needs_to_know"]),
        "wrong_defaults": len(with_default) - len(default_right),
        "vague_given_a_default": len(vague) - len(asked),
    }


def groups(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {"all": rows}
    by_source = defaultdict(list)
    for r in rows:
        if r["label_source"]:
            by_source[r["label_source"]].append(r)
    out |= {f"label_source={k}": v for k, v in sorted(by_source.items())}
    if not by_source:  # items labelled before the field existed
        cited = [r for r in rows if r["note_cites_index"]]
        out["note cites the index"] = cited
        out["note does not cite the index"] = [r for r in rows if not r["note_cites_index"]]
    return out


def verdict(summary: dict) -> dict:
    """The pre-registered success test, on the `all` group."""
    m1, m3 = summary["m1"], summary["m3"]
    return {
        "m1_met": m1 is not None and m1 >= M1_TARGET,
        "m3_met": m3 is not None and m3 >= M3_TARGET,
        "m2_default_good": summary["m2"] is not None and summary["m2"] >= M2_TARGET,
    }


def oracle_total(rows: list[dict], get) -> dict:
    """kg CO2e if the user picked the key's code whenever it is among the suggestions, against
    every categorisable item at its code. An upper bound; plain Python from exact-SQL factors."""
    covered = Decimal(0)
    full = Decimal(0)
    for r in rows:
        if not r["label"]:
            continue
        factor = lookup_emission_factor(r["label"], EPA_UNIT, EPA_FACTOR_YEAR)
        if factor.status != "ok":
            raise RuntimeError(f"No factor for {r['label']}: {factor.message}")
        usd = convert_currency(
            Decimal(r["amount"]),
            r["currency"],
            "USD",
            datetime.fromisoformat(r["spent_on"]).date(),
            get=get,
        )
        kg = Decimal(usd.data["converted_amount"]) * Decimal(factor.data["factor"]["factor"])
        full += kg
        if r["label"] in r["suggested"]:
            covered += kg
    return {
        "kg_if_user_picks_the_key_when_offered": str(covered),
        "kg_at_every_categorisable_label": str(full),
        "share": round(float(covered / full), 4) if full else None,
    }


def line(name: str, s: dict) -> str:
    def pct(x):
        return f"{x:.0%}" if x is not None else "-"

    return (
        f"  {name:30} M1 {n_of(s['m1_covered'], s['categorisable']):9} {pct(s['m1']):>4} | "
        f"default right {n_of(s['m2_default_right'], s['items_with_default']):9} {pct(s['m2']):>4}"
        f" ({s['items_with_default']} of {s['categorisable']} got a default) | "
        f"M3 {n_of(s['m3_asked'], s['vague']):8} {pct(s['m3']):>4}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("seen", "developed", "final", "final2"), required=True)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--top-k", type=int, default=factor_suggest.TOP_K)
    parser.add_argument("--show-misses", action="store_true", help="list items that missed")
    args = parser.parse_args(argv)

    if args.split in ("final", "final2") and not factor_suggest.SUGGESTION_DESIGN_FROZEN:
        print("The suggestion design is not frozen. Freeze it on the seen items first.")
        return 1

    key = load_spend_key()
    items = key.split(args.split)
    if not items:
        print(f"No items in split {args.split!r}.")
        return 1
    model, judge_model = configured_model(), get_settings().openai_model
    usage: list[dict] = []
    embed, rank = openai_embedder(model, usage), openai_ranker(usage)
    cache = Cache(CACHE_DIR, enabled=not args.no_cache)
    rows = [
        collect(
            i,
            embed=embed,
            rank=rank,
            cache=cache,
            model=model,
            judge_model=judge_model,
            k=args.top_k,
        )
        for i in items
    ]

    def get(url: str) -> tuple[int, str]:
        cached = cache.get("fx", digest(url))
        if cached is None:
            cached = list(_http_get(url))
            cache.put("fx", digest(url), cached)
        return cached[0], cached[1]

    git = git_state()
    dirty = " (DIRTY TREE - not a clean measurement)" if git["dirty"] else ""
    print(
        f"suggest eval, split {args.split}: {len(rows)} items; commit {git['commit'][:7]}{dirty}\n"
        f"  embedding {model}; ranker {judge_model}; fingerprint {judge_fingerprint()}; "
        f"top-k {args.top_k}; design frozen: {factor_suggest.SUGGESTION_DESIGN_FROZEN}"
    )
    by_group = {name: score(g) for name, g in groups(rows).items() if g}
    # The same judge output, showing only its first three: what suggestions 4 and 5 add. The
    # default does not depend on how many are shown, so it is the same in both views.
    first_three = score([r | {"suggested": r["suggested"][:3]} for r in rows])
    print("\nmeasures (success: M1 >= 85% and M3 >= 80%; default good at >= 75%):")
    for name, s in by_group.items():
        print(line(name, s))
    print(line("  (first three suggestions only)", first_three))
    v = verdict(by_group["all"])
    print(f"\nverdict on the pre-registered criteria: {v}")
    oracle = oracle_total(rows, get)
    print(
        f"\nif the user picks the key's code whenever it is offered (an upper bound): "
        f"{Decimal(oracle['kg_if_user_picks_the_key_when_offered']):.2f} of "
        f"{Decimal(oracle['kg_at_every_categorisable_label']):.2f} kg CO2e = {oracle['share']:.0%}"
    )
    if args.show_misses:
        print("\nmisses:")
        for r in rows:
            if r["label"] and not (accepted(r) & set(r["suggested"])):
                terms = [c["matched_term"] for c in r["candidates"] if c["matched_term"]][:2]
                print(
                    f"  {r['id']} {r['description']!r} label {r['label']} suggested "
                    f"{r['suggested']} terms {terms}"
                )
            elif not r["label"] and r["default"]:
                print(f"  {r['id']} VAGUE {r['description']!r} got default {r['default']}")

    out = {
        "eval": "suggest",
        "split": args.split,
        "run_at": datetime.now(UTC).isoformat(),
        "git": git,
        "key_sha256": file_sha256(SPEND_KEY_PATH),
        "embedding_model": model,
        "ranker_model": judge_model,
        "fingerprint": judge_fingerprint(),
        "top_k": args.top_k,
        "suggestions_shown": factor_suggest.SUGGESTIONS_SHOWN,
        "design_frozen": factor_suggest.SUGGESTION_DESIGN_FROZEN,
        "targets": {"m1": M1_TARGET, "m2": M2_TARGET, "m3": M3_TARGET},
        "groups": by_group,
        "first_three_only": first_three,
        "verdict": v,
        "upper_bound_total": oracle,
        "rows": rows,
        "usage": usage,
    }
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"suggest_{args.split}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nrun written to {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
