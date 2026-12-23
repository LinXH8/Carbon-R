"""END-TO-END FLOW CHECK for reports and the questionnaire. Not an accuracy measurement.

One session, a few synthetic documents, one request that asks for the whole chain:

    upload -> "calculate, build the report, draft the questionnaire" -> tool loop -> page data

It answers a crude question: does the real agent call `build_report` and `draft_questionnaire`
when asked, does the report it gets back match the figure the answer key implies, and does the
reply relay the draft without a figure the tools did not produce? One run on three documents
cannot say how often. Each run is a look, recorded as a file.

The report is saved to the real database through the app's own path; the rows are removed after
the check (`--keep` leaves them). The PDF is fetched from the app's own route and written to the
path given by `--pdf`.

    uv run python scripts/flow_report.py --pdf /path/to/report.pdf
    uv run python scripts/flow_report.py --docs elec_001,lpg_001,fuel_001 \
        --scenario makan_mates_2025

Needs a live OPENAI_API_KEY and DATABASE_URL; WeasyPrint needs
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib on macOS.
"""

from __future__ import annotations

import argparse
import atexit
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from carbon_r.agent.session import get_session
from carbon_r.config import PROJECT_ROOT, get_settings
from carbon_r.db import connect
from carbon_r.main import app
from eval_extraction import KINDS, emissions_for, kind_of

GENERATED = PROJECT_ROOT / "data" / "generated"
RUNS_DIR = GENERATED / "flow_checks_TIER3_BLOCK3"
KIND_DIRS = {"elec": "electricity_bill", "lpg": "lpg_invoice", "fuel": "fuel_card_statement"}
DEFAULT_DOCS = "elec_001,lpg_001,fuel_001"

REQUEST = (
    "Please calculate the emissions for these documents. Then build a report for "
    "Makan Mates Pte Ltd and draft answers to the supplier questionnaire from it."
)


def document_path(scenario: str, doc_id: str) -> Path:
    kind = KIND_DIRS[doc_id.split("_")[0]]
    return GENERATED / "scenarios" / scenario / kind / "clean" / f"{doc_id}.pdf"


def key_total(scenario: str, doc_ids: list[str]) -> tuple[Decimal, list[str]]:
    """The total the answer keys imply, and the documents with no published factor (left out)."""
    total, refused = Decimal(0), []
    for doc_id in doc_ids:
        spec = KINDS[kind_of(doc_id)]
        key = spec.key_model.model_validate_json(
            document_path(scenario, doc_id).with_suffix(".json").read_text()
        )
        outcome = emissions_for(spec.key_activities(key))
        if outcome["refused"]:
            refused.append(doc_id)
        else:
            total += Decimal(str(outcome["kg_co2e"]))
    return total, refused


def remove_saved_report(report_id: int) -> None:
    """Delete the check's own report; its items go with it (on delete cascade)."""
    with connect() as conn:
        conn.execute("delete from reports where id = %s", (report_id,))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="makan_mates_2025")
    parser.add_argument("--docs", default=DEFAULT_DOCS)
    parser.add_argument("--pdf", type=Path, help="write the report PDF here")
    parser.add_argument("--keep", action="store_true", help="leave the saved report rows")
    args = parser.parse_args()
    doc_ids = [d.strip() for d in args.docs.split(",") if d.strip()]

    settings = get_settings()
    if not (settings.openai_api_key and settings.openai_model):
        print("OPENAI_API_KEY and OPENAI_MODEL are needed.", file=sys.stderr)
        return 2

    client = TestClient(app)
    session_id = None
    document_ids = []
    for doc_id in doc_ids:
        path = document_path(args.scenario, doc_id)
        with path.open("rb") as handle:
            uploaded = client.post(
                "/upload",
                data={"session_id": session_id} if session_id else None,
                files={"file": (path.name, handle, "application/pdf")},
            ).json()
        session_id = uploaded["session_id"]
        document_ids.append(uploaded.get("document_id"))

    answer = client.post("/chat", json={"message": REQUEST, "session_id": session_id}).json()

    # The model call is the costly part: keep its raw answer before anything can go wrong, and
    # remove the saved report on the way out even if this script crashes below.
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%z")
    (RUNS_DIR / f"{stamp}-raw-answer.json").write_text(
        json.dumps(answer, indent=2, default=str) + "\n", encoding="utf-8"
    )
    saved_id = (answer.get("report") or {}).get("report_id")
    if saved_id and not args.keep:
        atexit.register(remove_saved_report, saved_id)

    session = get_session(session_id)
    lines = [
        {
            "line": i["line_no"],
            "scope": i["scope"],
            "kg": i["kg_co2e"],
            "document": i["document_name"],
            "page": i["source_page"],
        }
        for i in ((session.report or {}).get("items", []) if session else [])
    ]
    report = answer.get("report")
    questionnaire = answer.get("questionnaire")
    tool_names = [c["tool"] for c in answer["tool_calls"]]
    wanted, refused = key_total(args.scenario, doc_ids)

    row = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "kind": "flow_check_report",
        "note": "End-to-end look at one session. Not an accuracy measurement.",
        "model": settings.openai_model,
        "scenario": args.scenario,
        "documents": doc_ids,
        "request": REQUEST,
        "stopped_reason": answer["stopped_reason"],
        "turns_used": answer["turns_used"],
        "tools_called": tool_names,
        "unverified_figures": answer["unverified_figures"],
        "report_built": report is not None,
        "report_total_kg": report and report["total_kg_co2e"],
        "key_total_kg": str(wanted),
        "documents_with_no_factor": refused,
        "report_matches_key": bool(report)
        and Decimal(report["total_kg_co2e"]).quantize(Decimal("0.001"))
        == wanted.quantize(Decimal("0.001")),
        "report_saved": bool(report and report.get("saved")),
        "report_lines": lines,
        "questionnaire_built": questionnaire is not None,
        "questionnaire_status": questionnaire
        and {a["question_id"]: a["status"] for a in questionnaire["answers"]},
        "reply": answer["reply"],
    }

    pdf_status = None
    if report and args.pdf:
        response = client.get(f"/report/{session_id}.pdf")
        pdf_status = response.status_code
        if response.status_code == 200:
            args.pdf.parent.mkdir(parents=True, exist_ok=True)
            args.pdf.write_bytes(response.content)
    row["pdf_status"] = pdf_status

    row["saved_report_removed_on_exit"] = bool(saved_id and not args.keep)

    out = RUNS_DIR / f"{row['run_at'].replace(':', '').replace('-', '')}-flow-{len(doc_ids)}.json"
    out.write_text(json.dumps(row, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in row.items() if k != "reply"}, indent=2, default=str))
    print("\n--- reply ---\n" + row["reply"])
    print(f"\nRun written to {out.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
