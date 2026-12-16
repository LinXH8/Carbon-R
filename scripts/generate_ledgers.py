"""Generate the synthetic purchase ledgers (PDF + answer key) from the spend key.

    uv run python scripts/generate_ledgers.py            (or: make ledgers)

Reads `data/evals/spend_items.json` (hand-labelled, committed) and writes, git-ignored:

    data/generated/purchase_ledger/clean/ledger_NNN.pdf
                                         ledger_NNN.json    the answer key for that page
    data/generated/purchase_ledger/manifest.json

Six ledgers of nine rows: three from the dev split, three from the test split, alternating
between two layouts. Clean tier only: no scanned or photographed variant, which is a stated
scope cut. Deterministic for a seed.

WeasyPrint needs `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` on macOS; the Makefile's
`ledgers` target sets it.
"""

from __future__ import annotations

import json
from collections import Counter

from carbon_r.config import PROJECT_ROOT
from carbon_r.models.spend_key import load_spend_key
from carbon_r.synthgen.ledger import DEFAULT_SEED, GENERATOR_VERSION, build_ledgers
from carbon_r.synthgen.render import render_html, template_for, write_pdf

OUT_ROOT = PROJECT_ROOT / "data" / "generated" / "purchase_ledger"


def main() -> int:
    ledgers = build_ledgers(load_spend_key(), DEFAULT_SEED)
    tier_dir = OUT_ROOT / "clean"
    tier_dir.mkdir(parents=True, exist_ok=True)
    for ledger in ledgers:
        write_pdf(render_html(ledger), tier_dir / f"{ledger.doc_id}.pdf")
        (tier_dir / f"{ledger.doc_id}.json").write_text(
            ledger.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
    manifest = {
        "doc_kind": "purchase_ledger",
        "generator_version": GENERATOR_VERSION,
        "seed": DEFAULT_SEED,
        "document_count": len(ledgers),
        "counts": {
            "by_split": dict(Counter(d.split for d in ledgers)),
            "by_layout": dict(Counter(d.layout_id for d in ledgers)),
            "rows": sum(len(d.rows) for d in ledgers),
        },
        "templates": sorted({template_for(d) for d in ledgers}),
        "note": (
            "Synthetic documents; the business, references and every figure are fictional. "
            "Rows are the hand-labelled spend key's. The generator writes no category."
        ),
        "documents": [
            {
                "doc_id": d.doc_id,
                "file": f"clean/{d.doc_id}.pdf",
                "split": d.split,
                "layout_id": d.layout_id,
                "rows": len(d.rows),
                "currencies": d.currencies,
                "period_start": d.period_start.isoformat(),
                "period_end": d.period_end.isoformat(),
            }
            for d in ledgers
        ],
    }
    (OUT_ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {len(ledgers)} ledgers ({manifest['counts']['rows']} rows) to "
        f"{OUT_ROOT.relative_to(PROJECT_ROOT)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
