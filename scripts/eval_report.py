"""The report and questionnaire eval (Tier 3 Block 3), at calculation level.

No model call anywhere. Each of the 21 company-year scenarios runs through the real path

    truth activities -> exact SQL factor -> calculate_emissions -> build_report
                                                              -> draft_questionnaire

and the result is checked against totals this script computes a second, independent way
(exact rationals, as `eval_scenarios.py` does), so `build_report` is not checked against
itself. The criteria are in docs/blocks/TIER3_BLOCK3.md and were written before the first
run; nothing here is tuned to a result.

A second part does the same for spend-based Scope 3: each of the 24 synthetic purchase ledgers
goes through the real toolkit (`match_spend_item` with no `document_id`, so the code has to
supply the citation, then `calculate_emissions`, `build_report`, `draft_questionnaire`) and is
checked against an exact-rational total. The category is the key's own label, confirmed as a
user would, so the matcher's suggestions are not under test here.

What it does not measure: whether the agent calls `build_report` at the right time or relays
a draft faithfully (a model behaviour), extraction accuracy, the matcher's suggestions, or
usefulness to a customer.

    uv run python scripts/eval_report.py              (or: make eval-report)
    uv run python scripts/eval_report.py --scenario makan_mates_2025
    uv run python scripts/eval_report.py --ledger ledger_001
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from carbon_r.agent.audit import audit_figures
from carbon_r.agent.session import Session, StoredDocument
from carbon_r.agent.tools import Toolkit
from carbon_r.agent.toolspec import (
    BuildReportArgs,
    CalculateArgs,
    CalculatePair,
    DraftQuestionnaireArgs,
    MatchSpendItemArgs,
)
from carbon_r.config import PROJECT_ROOT
from carbon_r.models.spend_key import load_spend_key
from carbon_r.rag.scoring import Cache, digest
from carbon_r.synthgen.ledger import build_ledgers
from carbon_r.synthgen.scenario import (
    GENERATOR_VERSION,
    SCENARIO_SEED,
    SCENARIOS,
    build_scenario,
    scenario_by_id,
)
from carbon_r.tools.base import no_results, ok
from carbon_r.tools.calculate import calculate_emissions
from carbon_r.tools.company_year import SCOPE_OF_KIND
from carbon_r.tools.currency import _http_get, convert_currency
from carbon_r.tools.factor_suggest import EPA_FACTOR_YEAR, EPA_UNIT
from carbon_r.tools.factors import lookup_emission_factor
from carbon_r.tools.questionnaire import draft_questionnaire
from carbon_r.tools.report import build_report
from carbon_r.tools.spend import spend_activity
from eval_extraction import LOOKUP_RETRIES, _factor, git_state
from eval_scenarios import FACTOR_SELECTORS, PER_FACTOR_UNIT, round_half_up, truth_activities

RUNS_DIR = PROJECT_ROOT / "data" / "generated" / "eval_runs_TIER3_BLOCK3_REPORT"
FX_CACHE = PROJECT_ROOT / "data" / "generated" / "eval_cache" / "spend"
THRESHOLD_TONNES = Fraction(25000)  # Carbon Pricing Act 2018, Second Schedule

CHECKS = (
    "total_exact",
    "scope_split_exact",
    "total_is_sum_of_lines",
    "lines_cited",
    "questionnaire_figures",
    "questionnaire_open_items",
    "questionnaire_audit",
    "tax_note_exact",
)

CITATION_FIELDS = ("publisher", "source_document", "source_url", "unit")

SPEND_CHECKS = (
    "spend_total_exact",
    "spend_scope_exact",
    "spend_total_is_sum_of_lines",
    "spend_line_per_row",
    "spend_lines_cite_ledger",
    "spend_log_told_ledger",
    "spend_questionnaire",
)


def build_inputs(scenario, seed: int = SCENARIO_SEED) -> tuple[dict, dict, dict, dict]:
    """(calculations, activity->document, document names, expected exact kg per scope).

    One calculation per document, from its truth activities in the reporting year whose
    factor is published. The expected sums use the second route, not `calculate_emissions`."""
    calculations: dict[str, dict] = {}
    activity_documents: dict[str, str] = {}
    names: dict[str, str] = {}
    expected = {1: Fraction(0), 2: Fraction(0)}
    for document in build_scenario(scenario, seed):
        pairs, refs = [], []
        for activity in truth_activities(document):
            if activity["factor_year"] != scenario.reporting_year:
                continue
            category, unit = FACTOR_SELECTORS[activity["kind"]]
            result = _factor(category, unit, activity["factor_year"])
            if result.status != "ok":
                continue
            factor = result.data["factor"]
            pairs.append({"activity": activity, "factor": factor})
            conversion = PER_FACTOR_UNIT.get((activity["unit"], factor["unit"]), Fraction(1))
            expected[SCOPE_OF_KIND[document.doc_kind]] += (
                Fraction(activity["amount"]) * Fraction(str(factor["factor"])) * conversion
            )
            ref = f"act_{len(activity_documents) + 1}"
            activity_documents[ref] = document.doc_id
            refs.append(ref)
        if not pairs:
            continue
        calculated = calculate_emissions(pairs=pairs)
        if calculated.status != "ok":
            continue
        calculations[f"calc_{len(calculations) + 1}"] = calculated.data | {
            "document_ids": [document.doc_id],
            "activity_refs": refs,
        }
        names[document.doc_id] = f"{document.doc_id}.pdf"
    return calculations, activity_documents, names, expected


def evaluate_scenario(scenario, seed: int = SCENARIO_SEED) -> dict:
    calculations, activity_documents, names, expected = build_inputs(scenario, seed)
    built = build_report(
        calculations,
        activity_documents=activity_documents,
        document_names=names,
        company_name=scenario.company,
    )
    base = {"scenario_id": scenario.scenario_id, "company": scenario.company}
    if built.status != "ok":
        return base | {
            "status": built.status,
            "passed": False,
            "checks": dict.fromkeys(CHECKS, False),
        }
    report = built.data | {"required_disclosures": []}
    draft = draft_questionnaire(report)
    answers = {a["question_id"]: a for a in (draft.data or {}).get("answers", [])}

    total_want = round_half_up(expected[1] + expected[2])
    present = {s for s in (1, 2) if expected[s] != 0}
    by_scope = report["kg_co2e_by_scope"]
    items = report["items"]
    scope1_tonnes = expected[1] / 1000

    def scope_answer_ok(scope: int) -> bool:
        answer = answers.get(f"scope{scope}")
        if answer is None:
            return False
        if scope in present:
            return (
                answer["status"] == "answered"
                and f"{round_half_up(expected[scope]):,}" in answer["answer"]
            )
        return answer["status"] == "needs_input" and not answer["report_lines"]

    answer_text = " ".join(a["answer"] for a in answers.values())
    payloads = [{"tool": "draft_questionnaire", "status": "ok", "message": "", "data": draft.data}]
    tax = report["tax_note"]

    checks = {
        "total_exact": Decimal(report["total_kg_co2e"]) == total_want,
        "scope_split_exact": all(
            (str(s) in by_scope and Decimal(by_scope[str(s)]) == round_half_up(expected[s]))
            if s in present
            else str(s) not in by_scope
            for s in (1, 2)
        ),
        "total_is_sum_of_lines": Decimal(report["total_kg_co2e"])
        == sum((Decimal(i["kg_co2e_exact"]) for i in items), Decimal(0)).quantize(Decimal("0.001")),
        "lines_cited": bool(items)
        and all(
            all(i["factor"].get(field) for field in CITATION_FIELDS)
            and i["factor"].get("year_used")
            and i["factor"].get("source_page")
            and i["document_name"]
            and i["source_page"] == 1
            for i in items
        ),
        "questionnaire_figures": scope_answer_ok(1) and scope_answer_ok(2),
        "questionnaire_open_items": all(
            answers[q]["status"] == "needs_input" for q in ("target", "assurance")
        ),
        "questionnaire_audit": audit_figures(answer_text, payloads) == [],
        "tax_note_exact": tax["reaches_threshold"] == (scope1_tonnes >= THRESHOLD_TONNES)
        and (tax["reaches_threshold"] or tax["indicative_tax_sgd"] is None),
    }
    return base | {
        "status": built.status,
        "lines": len(items),
        "documents": len(calculations),
        "checks": checks,
        "passed": all(checks.values()),
        "got": {"total_kg": report["total_kg_co2e"], "by_scope": by_scope},
        "expected": {
            "total_kg": str(total_want),
            "by_scope": {str(s): str(round_half_up(expected[s])) for s in sorted(present)},
        },
        "needs_input": draft.data["needs_input"],
    }


# --- spend-based Scope 3: the purchase ledgers ----------------------------------------------


def cached_fx_getter(live: list[str]):
    """Exchange-rate responses cached under the same keys `eval_ledger_total.py` uses, so a rate
    already recorded is the one used. A miss fetches from Frankfurter and is noted in `live`."""
    cache = Cache(FX_CACHE, True)

    def get(url: str) -> tuple[int, str]:
        cached = cache.get("fx", digest(url))
        if cached is None:
            cached = list(_http_get(url))
            cache.put("fx", digest(url), cached)
            live.append(url)
        return cached[0], cached[1]

    return get


def evaluate_ledger(ledger, items: dict, get) -> dict:
    """One ledger's categorisable rows through the toolkit, then the report and questionnaire."""
    base = {"scenario_id": ledger.doc_id, "company": ledger.business_name, "split": ledger.split}
    rows = [r for r in ledger.rows if items[r.item_id].categorisable]
    if not rows:
        return base | {"status": "skipped", "passed": None, "checks": {}}

    filename = f"{ledger.doc_id}.pdf"
    session = Session(session_id=f"sess_{ledger.doc_id}")
    session.add_document(
        StoredDocument(ledger.doc_id, filename, "application/pdf", 0, Path(filename))
    )
    session.readings[ledger.doc_id] = {
        "document_kind": "purchase_ledger",
        "normalised": {
            "rows": [
                {
                    "description": r.description,
                    "amount": str(r.amount),
                    "currency": r.currency,
                    "spent_on": r.date.isoformat(),
                }
                for r in ledger.rows
            ]
        },
    }
    chosen: dict[str, str] = {}
    logged: list[dict] = []

    def log(session_id, description, match, **context):
        logged.append(context)
        return ok({"spend_item_id": len(logged)}, "not logged in an eval")

    toolkit = Toolkit(
        session,
        suggest=lambda description, **_: no_results(
            "Suggested categories, awaiting the user's confirmation",
            {
                "awaiting_confirmation": True,
                "suggestions": [],
                "candidates": [{"category": chosen["now"]}],
            },
        ),
        spend=lambda description, amount, currency, spent_on: spend_activity(
            description,
            amount,
            currency,
            spent_on,
            convert=lambda a, f, t, on: convert_currency(a, f, t, on, get=get),
        ),
        log_spend=log,
        save_report=lambda *_: ok({"report_id": 0}, "not saved in an eval"),
    )

    pairs: list[CalculatePair] = []
    expected = Fraction(0)
    for row in rows:
        item = items[row.item_id]
        chosen["now"] = item.category
        args = MatchSpendItemArgs(  # no document_id: the code has to supply the citation
            description=row.description,
            amount=str(row.amount),
            currency=row.currency,
            spent_on=row.date.isoformat(),
        )
        toolkit.match_spend_item(args)
        done = toolkit.match_spend_item(
            args.model_copy(update={"confirmed_category": item.category})
        )
        if done.status != "ok" or done.data is None:
            return base | {
                "status": done.status,
                "passed": False,
                "checks": dict.fromkeys(SPEND_CHECKS, False),
                "message": done.message,
            }
        pairs.append(
            CalculatePair(
                activity_ref=done.data["activity_ref"], factor_ref=done.data["factor_ref"]
            )
        )
        factor = lookup_emission_factor(item.category, EPA_UNIT, EPA_FACTOR_YEAR).data["factor"]
        rate = convert_currency(row.amount, row.currency, "USD", row.date, get=get).data["rate"]
        expected += Fraction(str(row.amount)) * Fraction(rate) * Fraction(str(factor["factor"]))

    calculated = toolkit.calculate_emissions(CalculateArgs(pairs=pairs))
    built = toolkit.build_report(BuildReportArgs(company_name=ledger.business_name))
    if calculated.status != "ok" or built.status != "ok" or built.data is None:
        return base | {
            "status": built.status,
            "passed": False,
            "checks": dict.fromkeys(SPEND_CHECKS, False),
            "message": built.message,
        }
    report = built.data
    drafted = toolkit.draft_questionnaire(DraftQuestionnaireArgs())
    answers = {a["question_id"]: a for a in drafted.data["answers"]}
    want = round_half_up(expected)
    lines = report["items"]
    scope3 = answers["scope3"]

    checks = {
        "spend_total_exact": Decimal(report["total_kg_co2e"]) == want,
        "spend_scope_exact": report["kg_co2e_by_scope"] == {"3": str(want)},
        "spend_total_is_sum_of_lines": Decimal(report["total_kg_co2e"])
        == sum((Decimal(i["kg_co2e_exact"]) for i in lines), Decimal(0)).quantize(Decimal("0.001")),
        "spend_line_per_row": len(lines) == len(rows)
        and len({i["spend_item_id"] for i in lines}) == len(rows),
        "spend_lines_cite_ledger": bool(lines)
        and all(
            i["document_id"] == ledger.doc_id
            and i["document_name"] == filename
            and i["source_page"] == 1
            and i["spend_item_id"]
            and all(i["factor"].get(field) for field in (*CITATION_FIELDS, "year_used"))
            for i in lines
        ),
        "spend_log_told_ledger": len(logged) == 2 * len(rows)
        and all(
            c.get("document_id") == ledger.doc_id and c.get("document_name") == filename
            for c in logged
        ),
        "spend_questionnaire": scope3["status"] == "answered"
        and f"{want:,}" in scope3["answer"]
        and "indicative" in scope3["answer"].lower()
        and all(
            answers[q]["status"] == "needs_input" and not answers[q]["report_lines"]
            for q in ("scope1", "scope2")
        ),
    }
    return base | {
        "status": built.status,
        "lines": len(lines),
        "checks": checks,
        "passed": all(checks.values()),
        "got": {"total_kg": report["total_kg_co2e"], "by_scope": report["kg_co2e_by_scope"]},
        "expected": {"total_kg": str(want), "by_scope": {"3": str(want)}},
    }


def run_all(scenarios=SCENARIOS, ledger_ids: list[str] | None = None) -> dict:
    key = load_spend_key()
    items = {i.id: i for i in key.items}
    ledgers = [d for d in build_ledgers(key) if ledger_ids is None or d.doc_id in ledger_ids]
    live: list[str] = []
    get = cached_fx_getter(live)
    return {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_state(),
        "seed": SCENARIO_SEED,
        "generator_version": GENERATOR_VERSION,
        "scenarios": [evaluate_scenario(s) for s in scenarios],
        "ledgers": [evaluate_ledger(d, items, get) for d in ledgers],
        "fx_fetched_live": len(live),
        "factor_lookup_retries": list(LOOKUP_RETRIES),
    }


def _print_block(title: str, names: tuple[str, ...], rows: list[dict]) -> None:
    total = len(rows)
    print(f"\n{title}")
    for name in names:
        passed = sum(bool(r["checks"].get(name)) for r in rows)
        print(f"  {name:28} {passed:3} of {total}{'' if passed == total else '   <-'}")
    print(f"  {'every check':28} {sum(r['passed'] is True for r in rows):3} of {total}\n")
    for r in rows:
        mark = {True: "ok  ", False: "FAIL", None: "skip"}[r["passed"]]
        got = r.get("got", {})
        print(
            f"  {mark} {r['scenario_id']:30} {r.get('lines', 0):3} lines  "
            f"total {got.get('total_kg', '-'):>14} kg  open: {', '.join(r.get('needs_input', []))}"
        )
        failed = [name for name, passed in r["checks"].items() if not passed]
        if failed:
            print(f"         failed: {', '.join(failed)}")
            print(f"         got      {json.dumps(r.get('got'), default=str)}")
            print(f"         expected {json.dumps(r.get('expected'), default=str)}")
            if r.get("message"):
                print(f"         message  {r['message']}")


def report_run(run: dict) -> int:
    git = run["git"]
    dirty = " (DIRTY TREE - not a clean measurement)" if git["dirty"] else ""
    print("\nCarbon R report eval - calculation level, 0 model calls")
    print(f"  commit {git['commit'][:7]}{dirty}  seed {run['seed']}  {run['generator_version']}")
    if run["scenarios"]:
        _print_block(
            f"{len(run['scenarios'])} company-year scenarios: truth -> exact SQL factor -> "
            "calculate -> build_report -> questionnaire",
            CHECKS,
            run["scenarios"],
        )
    if run["ledgers"]:
        _print_block(
            f"{len(run['ledgers'])} purchase ledgers: spend rows (no document_id passed) -> "
            "calculate -> build_report -> questionnaire",
            SPEND_CHECKS,
            run["ledgers"],
        )
        print(f"  exchange rates fetched live this run: {run['fx_fetched_live']}")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = run["run_at"].replace(":", "").replace("-", "")
    path = RUNS_DIR / f"{stamp}.json"
    path.write_text(json.dumps(run, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"\nRun written to {path.relative_to(PROJECT_ROOT)}")
    rows = [*run["scenarios"], *run["ledgers"]]
    return 0 if all(r["passed"] is not False for r in rows) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", help="one scenario id; default every scenario")
    parser.add_argument("--ledger", help="one ledger id (e.g. ledger_001); default every ledger")
    args = parser.parse_args()
    if args.scenario:
        return report_run(run_all([scenario_by_id(args.scenario)], ledger_ids=[]))
    if args.ledger:
        return report_run(run_all([], ledger_ids=[args.ledger]))
    return report_run(run_all())


if __name__ == "__main__":
    sys.exit(main())
