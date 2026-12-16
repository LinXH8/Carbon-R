"""The spend-matching eval: does a purchase description reach the right EPA category?

    uv run python scripts/eval_spend.py --split dev            (or: make eval-spend)
    uv run python scripts/eval_spend.py --split test             once, after freezing (spent)
    uv run python scripts/eval_spend.py --split pool             dev + test, the tuning set
    uv run python scripts/eval_spend.py --split holdout          once, after the retune is frozen

Scored against the hand-labelled key `data/evals/spend_items.json` (rule 4: labelled by the
author from the EPA titles, never from model output). Each item is run through the real chain
with the retrieval floor OFF and the judge ALWAYS asked, and the raw outputs (top-5 candidates
and similarities, the judge's pick and confidence) are stored. The shipped decision function
`factor_match._resolve` is then applied to those stored outputs at any pair of thresholds, so
one run of 27 judge calls supports a whole sweep and the numbers for a threshold pair are
exactly what the tool would have done.

Outcomes, per item, at a threshold pair:

    exact        matched, and it is the author's main label
    acceptable   matched, and it is one of the author's alternates
    wrong        matched a category the author did not accept
    put back     "please categorise this item" - right for an item the author could not
                 categorise, a miss for one the author could

    For an item the author labelled as not categorisable, `put back` is the correct outcome
    and any match is wrong.

The thresholds
--------------
`--split dev` prints the sweep and the item-by-item table. Choosing the values is a judgement
made from it and recorded in docs/blocks/TIER3_BLOCK2.md; they are then frozen in
`tools/factor_match.py` (`THRESHOLDS_FROZEN = True`). `--split test` refuses to run while they
are provisional, so the test split cannot be used to choose them.

The run JSON is committed, so it holds the invented descriptions, EPA category ids and titles
(public domain), similarities, and the judge's pick and confidence. It does not hold the EPA
factor values: the eval does not read them.

Local only: needs the embedded categories, a database and an API key.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from itertools import product

from carbon_r.config import PROJECT_ROOT, get_settings
from carbon_r.models.spend_key import SPEND_KEY_PATH, SpendItem, load_spend_key
from carbon_r.rag.embed import configured_model, openai_embedder
from carbon_r.rag.scoring import Cache, digest, file_sha256, git_state, n_of
from carbon_r.tools import factor_match
from carbon_r.tools.factor_match import (
    Candidate,
    CategoryChoice,
    _resolve,
    judge_fingerprint,
    openai_judge,
    retrieve,
)

RUNS_DIR = PROJECT_ROOT / "data" / "evals" / "runs"
CACHE_DIR = PROJECT_ROOT / "data" / "generated" / "eval_cache" / "spend"
FLOORS = (0.0, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.55)
CONFIDENCES = (0.55, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95)


def collect(
    item: SpendItem, *, embed, judge, cache: Cache, model: str, judge_model: str, k: int
) -> dict:
    """The raw chain outputs for one item. No threshold is applied here."""
    key = digest(model, item.description)
    vector = cache.get("embedding", key)
    if vector is None:
        (vector,) = embed([item.description])
        cache.put("embedding", key, vector)
    candidates = retrieve(item.description, k=k, embed=lambda _: [vector])

    jkey = digest(
        judge_model, judge_fingerprint(), item.description, *(c.category for c in candidates)
    )
    cached = cache.get("judgement", jkey)
    if cached is None:
        choice = judge(item.description, candidates)
        cache.put("judgement", jkey, choice.model_dump())
    else:
        choice = CategoryChoice.model_validate(cached)
    return {
        "id": item.id,
        "split": item.split,
        "description": item.description,
        "label": item.category,
        "alt_labels": sorted(item.acceptable_categories - {item.category}),
        "review": item.review,
        "candidates": [
            c.model_dump(mode="json") | {"similarity": round(c.similarity, 4)} for c in candidates
        ],
        "best_similarity": round(candidates[0].similarity, 4) if candidates else None,
        "label_rank": next(
            (i for i, c in enumerate(candidates, 1) if c.category == item.category), None
        ),
        "acceptable_rank": next(
            (i for i, c in enumerate(candidates, 1) if c.category in item.acceptable_categories),
            None,
        ),
        "judge": choice.model_dump(),
    }


def decide(row: dict, floor: float, confidence: float) -> dict:
    """What the shipped decision function does with this item at these thresholds."""
    candidates = [Candidate.model_validate(c) for c in row["candidates"]]
    choice = CategoryChoice.model_validate(row["judge"])
    refusal, chosen = _resolve(
        row["description"],
        candidates,
        choice if candidates and candidates[0].similarity >= floor else None,
        retrieval_floor=floor,
        confidence_threshold=confidence,
    )
    categorisable = row["label"] is not None
    acceptable = ({row["label"], *row["alt_labels"]}) if categorisable else set()
    if refusal is not None:
        outcome = "put_back"
        level = refusal.data["refusal_level"]
        correct = not categorisable
    else:
        level = None
        if chosen.category == row["label"]:
            outcome, correct = "exact", True
        elif chosen.category in acceptable:
            outcome, correct = "acceptable", True
        else:
            outcome, correct = "wrong", False
    return {"outcome": outcome, "correct": correct, "refusal_level": level}


def summarise(rows: list[dict], floor: float, confidence: float) -> dict:
    cat = [r for r in rows if r["label"] is not None]
    non = [r for r in rows if r["label"] is None]
    cat_out = [decide(r, floor, confidence)["outcome"] for r in cat]
    non_out = [decide(r, floor, confidence)["outcome"] for r in non]
    return {
        "floor": floor,
        "confidence": confidence,
        "categorisable": len(cat),
        "exact": cat_out.count("exact"),
        "acceptable": cat_out.count("acceptable"),
        "wrong": cat_out.count("wrong"),
        "put_back": cat_out.count("put_back"),
        "not_categorisable": len(non),
        "non_put_back": non_out.count("put_back"),
        "non_matched": len(non_out) - non_out.count("put_back"),
    }


def retrieval_summary(rows: list[dict]) -> dict:
    cat = [r for r in rows if r["label"] is not None]
    return {
        "categorisable": len(cat),
        "label_at_1": sum(r["label_rank"] == 1 for r in cat),
        "label_in_k": sum(r["label_rank"] is not None for r in cat),
        "acceptable_at_1": sum(r["acceptable_rank"] == 1 for r in cat),
        "acceptable_in_k": sum(r["acceptable_rank"] is not None for r in cat),
        "judge_exact": sum(r["judge"]["chosen_category"] == r["label"] for r in cat),
        "judge_acceptable": sum(
            r["judge"]["chosen_category"] in ({r["label"], *r["alt_labels"]}) for r in cat
        ),
    }


# The author's weighting for the retune (docs/blocks/TIER3_BLOCK2.md, "The retune: selection
# rule"): a wrong match, or a vague item matched, is five times as bad as a categorisable item
# put back.
WRONG_COST = 5


def cost(s: dict) -> int:
    """The retune's cost of a summary: 5 per bad match, 1 per categorisable item put back."""
    return WRONG_COST * (s["wrong"] + s["non_matched"]) + s["put_back"]


def baseline_cost(s: dict) -> int:
    """Putting back every categorisable item: the cost to beat."""
    return s["categorisable"]


def pick(sweep: list[dict], floor: float) -> dict:
    """The pre-registered choice: lowest cost at the fixed floor, a tie to the higher confidence."""
    candidates = [s for s in sweep if s["floor"] == floor]
    return min(candidates, key=lambda s: (cost(s), -s["confidence"]))


def line(s: dict) -> str:
    c, n = s["categorisable"], s["not_categorisable"]
    return (
        f"floor {s['floor']:.2f} conf {s['confidence']:.2f} | categorisable: exact "
        f"{n_of(s['exact'], c):7} acceptable {s['acceptable']:2} wrong {s['wrong']:2} "
        f"put back {s['put_back']:2} | not categorisable: put back {n_of(s['non_put_back'], n)}"
        f", wrongly matched {s['non_matched']} | cost {cost(s)}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("dev", "test", "holdout", "pool"), required=True)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument(
        "--top-k",
        type=int,
        default=factor_match.TOP_K,
        help="candidates shown to the judge (default: the shipped TOP_K)",
    )
    args = parser.parse_args(argv)

    if args.split in ("test", "holdout") and not factor_match.THRESHOLDS_FROZEN:
        print("The thresholds are still provisional. Freeze them from the dev split first.")
        return 1
    if reason := factor_match.split_gate(args.split):
        print(reason)
        return 1
    held_out = args.split not in factor_match.TUNED_ON and args.split != "pool"

    key = load_spend_key()
    items = key.split(args.split)
    model, judge_model = configured_model(), get_settings().openai_model
    usage: list[dict] = []
    embed, judge = openai_embedder(model, usage), openai_judge(usage)
    cache = Cache(CACHE_DIR, enabled=not args.no_cache)
    rows = [
        collect(
            i,
            embed=embed,
            judge=judge,
            cache=cache,
            model=model,
            judge_model=judge_model,
            k=args.top_k,
        )
        for i in items
    ]

    git = git_state()
    dirty = " (DIRTY TREE - not a clean measurement)" if git["dirty"] else ""
    floor, conf = factor_match.RETRIEVAL_FLOOR, factor_match.CONFIDENCE_THRESHOLD
    print(
        f"spend matching eval, split {args.split}: {len(rows)} items; commit "
        f"{git['commit'][:7]}{dirty}\n  embedding {model}; judge {judge_model}; judge "
        f"fingerprint {judge_fingerprint()}; thresholds frozen: {factor_match.THRESHOLDS_FROZEN}"
    )
    r = retrieval_summary(rows)
    print(
        f"\nretrieval (no thresholds), {r['categorisable']} categorisable items: label @1 "
        f"{r['label_at_1']}, in top-k {r['label_in_k']}; acceptable @1 "
        f"{r['acceptable_at_1']}, in top-k {r['acceptable_in_k']}; judge exact "
        f"{r['judge_exact']}, judge acceptable {r['judge_acceptable']}"
    )
    shipped = summarise(rows, floor, conf)
    print(f"\nat the shipped thresholds:\n  {line(shipped)}")
    sweep = None
    if args.split in ("dev", "pool"):
        sweep = [summarise(rows, f, c) for f, c in product(FLOORS, CONFIDENCES)]
        print(f"\nsweep ({args.split}; the choice is recorded in the block record):")
        for s in sweep:
            print("  " + line(s))
        chosen = pick(sweep, factor_match.RETRIEVAL_FLOOR)
        base = baseline_cost(chosen)
        print(
            f"\npre-registered rule (wrong = {WRONG_COST}, put back = 1), floor "
            f"{factor_match.RETRIEVAL_FLOOR}: lowest cost {cost(chosen)} at confidence "
            f"{chosen['confidence']}; baseline (put back every categorisable item) {base}; "
            f"adequate (at least 25% below baseline): {cost(chosen) <= 0.75 * base}"
        )
        print("\nitem by item at the shipped thresholds:")
        for row in rows:
            d = decide(row, floor, conf)
            print(
                f"  {row['id']} {d['outcome']:10} {'ok ' if d['correct'] else 'BAD'} "
                f"sim {row['best_similarity']} conf {row['judge']['confidence']:.2f} "
                f"judge {row['judge']['chosen_category']} label {row['label']} | "
                f"{row['description']}"
            )

    out = {
        "eval": "spend_matching",
        "split": args.split,
        # False when the thresholds were chosen on this split: then it is a tuning result.
        "held_out": held_out,
        "tuned_on": list(factor_match.TUNED_ON),
        "run_at": datetime.now(UTC).isoformat(),
        "git": git,
        "key_sha256": file_sha256(SPEND_KEY_PATH),
        "top_k": args.top_k,
        "embedding_model": model,
        "judge_model": judge_model,
        "judge_fingerprint": judge_fingerprint(),
        "thresholds": {
            "floor": floor,
            "confidence": conf,
            "frozen": factor_match.THRESHOLDS_FROZEN,
        },
        "retrieval": r,
        "at_shipped_thresholds": shipped,
        "cost_at_shipped": cost(shipped),
        "wrong_cost": WRONG_COST,
        "sweep": sweep,
        "rows": rows,
        "usage": usage,
    }
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"spend_{args.split}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nrun written to {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
