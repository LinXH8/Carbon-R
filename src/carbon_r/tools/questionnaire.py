"""`draft_questionnaire` - answers to a short supplier questionnaire, from a built report.

Every answer here is assembled by code from the report `build_report` made, so no figure in
a draft was typed by the model (rule 1) and each one names the report lines it rests on
(rule 2). The model's part is to choose the tool and relay the result; it is not asked to
write the answers, because an answer that is a sentence with a number in it is exactly what
it must not be trusted to produce.

A question the report cannot answer comes back as `needs_input` with the reason, never a
guess (rule 7). Two cases matter. "No Scope 1 lines" is not "zero Scope 1 emissions": the
report only holds what was calculated from documents the user gave. And a reduction target,
or assurance the company arranged itself, is the company's to state, not Carbon R's.

The question set is generic and hand-written, so it is not any customer's form. Peer
examples are verified `lookup_peer_disclosure` figures from this session, quoted as printed
with their citation and caveat: never summed, converted, ranked or compared by arithmetic.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from carbon_r.tools.base import ToolResult, no_results, ok
from carbon_r.tools.peer import PEER_CAVEAT

TONNE_PLACES = Decimal("0.001")

AnswerStatus = Literal["answered", "needs_input"]


class Question(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    text: str


QUESTIONS: tuple[Question, ...] = (
    Question(id="scope1", text="What were your Scope 1 (direct) greenhouse-gas emissions?"),
    Question(
        id="scope2",
        text="What were your Scope 2 (purchased electricity) greenhouse-gas emissions?",
    ),
    Question(id="scope3", text="What were your Scope 3 (value chain) greenhouse-gas emissions?"),
    Question(
        id="method",
        text="How were these emissions calculated, and which emission factors were used?",
    ),
    Question(id="assurance", text="Have these figures been independently assured?"),
    Question(id="target", text="Do you have an emissions reduction target?"),
    Question(id="carbon_tax", text="Is your business subject to Singapore's carbon tax?"),
    Question(id="peers", text="How do your emissions compare with those of similar companies?"),
)


class Answer(BaseModel):
    """One drafted answer, and what it rests on."""

    model_config = ConfigDict(frozen=True)

    question_id: str
    question: str
    status: AnswerStatus
    answer: str = Field(description="The drafted answer; every figure in it came from the report")
    report_lines: list[int] = Field(
        default_factory=list, description="`line_no` of the report items the answer rests on"
    )
    peer_examples: list[str] = Field(
        default_factory=list, description="Verified peer figures, as printed, with their citation"
    )


def _tonnes(kg: str) -> str:
    return str((Decimal(kg) / Decimal(1000)).quantize(TONNE_PLACES, ROUND_HALF_UP))


def _scope_answer(question: Question, scope: int, report: dict) -> Answer:
    lines = [i for i in report["items"] if i["scope"] == scope]
    kg = report["kg_co2e_by_scope"].get(str(scope))
    if not lines or kg is None:
        return Answer(
            question_id=question.id,
            question=question.text,
            status="needs_input",
            answer=(
                f"No Scope {scope} activity was calculated in this report. That is not a "
                f"statement that Scope {scope} emissions were zero; it means no document "
                f"covering them has been processed. Provide the relevant documents, or state "
                f"the figure and its basis yourself."
            ),
        )
    methods = sorted({i["method"] for i in lines if i["method"]})
    method_text = f" ({', '.join(methods)})" if methods else ""
    extra = ""
    if scope == 3:
        extra = (
            " Spend-based Scope 3 figures are indicative with high uncertainty: they apply "
            "industry-average factors to money spent."
        )
    return Answer(
        question_id=question.id,
        question=question.text,
        status="answered",
        answer=(
            f"{kg} kg CO2e ({_tonnes(kg)} tonnes CO2e){method_text}, from "
            f"{len(lines)} calculated line(s).{extra}"
        ),
        report_lines=[i["line_no"] for i in lines],
    )


def _method_answer(question: Question, report: dict) -> Answer:
    seen: dict[tuple[str, int, str], int] = {}
    for item in report["items"]:
        factor = item["factor"]
        key = (factor["publisher"], factor["year_used"], factor["category"])
        seen.setdefault(key, item["line_no"])
    parts = [f"{category} ({publisher}, {year})" for (publisher, year, category) in sorted(seen)]
    non_sg = sorted({i["factor"]["jurisdiction"] for i in report["items"]} - {"SG"})
    jurisdiction = (
        f" Factors from outside Singapore were used ({', '.join(non_sg)}) and are labelled as "
        "such in the report."
        if non_sg
        else ""
    )
    return Answer(
        question_id=question.id,
        question=question.text,
        status="answered",
        answer=(
            "Each figure is a quantity read from a source document multiplied by a published "
            "emission factor, with the arithmetic done in code. Factors used: "
            + "; ".join(parts)
            + "."
            + jurisdiction
        ),
        report_lines=sorted(seen.values()),
    )


def _assurance_answer(question: Question) -> Answer:
    return Answer(
        question_id=question.id,
        question=question.text,
        status="needs_input",
        answer=(
            "These figures are estimates calculated from the documents provided and have not "
            "been independently assured. Whether your company has had its emissions assured "
            "by someone else is for you to state."
        ),
    )


def _target_answer(question: Question) -> Answer:
    return Answer(
        question_id=question.id,
        question=question.text,
        status="needs_input",
        answer=(
            "A reduction target is your company's decision and is not in any document "
            "processed here. State it yourself, or say that none has been set."
        ),
    )


def _tax_answer(question: Question, report: dict) -> Answer:
    note = report.get("tax_note") or {}
    return Answer(
        question_id=question.id,
        question=question.text,
        status="answered",
        answer=f"{note.get('text', '')} (Source: {note.get('source', '')}.)",
        report_lines=[i["line_no"] for i in report["items"] if i["scope"] == 1],
    )


def peer_lines(peer_payloads: Sequence[dict[str, Any]]) -> list[str]:
    """Verified peer figures from this session's lookups, as printed, each once. Pure."""
    lines: list[str] = []
    for payload in peer_payloads:
        if payload.get("tool") != "lookup_peer_disclosure" or payload.get("status") != "ok":
            continue
        for fig in (payload.get("data") or {}).get("figures", []):
            line = (
                f"{fig['company']}, {fig['row_label']} [{fig['column_header']}]: "
                f"{fig['figure_printed']} {fig['unit']} ({fig['citation']})"
            )
            if fig.get("caveat_printed"):
                line += f". Caveat printed with it: {fig['caveat_printed']}"
            if line not in lines:
                lines.append(line)
    return lines


def _peer_answer(question: Question, examples: list[str]) -> Answer:
    if not examples:
        return Answer(
            question_id=question.id,
            question=question.text,
            status="needs_input",
            answer=(
                "No verified peer figure has been looked up in this session. Ask for a "
                "specific peer's disclosure (for example a company and scope) and it can be "
                "added here as printed. Carbon R does not rank companies or compute a "
                "comparison."
            ),
        )
    return Answer(
        question_id=question.id,
        question=question.text,
        status="answered",
        answer=(
            "Verified figures from other companies' own reports are listed below as printed. "
            "They are not directly comparable with yours: boundaries, years and methods "
            "differ. " + PEER_CAVEAT
        ),
        peer_examples=examples,
    )


def draft_questionnaire(
    report: dict[str, Any] | None, peer_payloads: Sequence[dict[str, Any]] = ()
) -> ToolResult:
    """The drafted answers for `QUESTIONS`, from a `build_report` payload. Pure."""
    if not report or not report.get("items"):
        return no_results(
            "There is no report to draft answers from. Build a report first (build_report); "
            "answers are drawn from its lines, never from a figure typed in."
        )
    by_id = {q.id: q for q in QUESTIONS}
    examples = peer_lines(peer_payloads)
    answers = [
        _scope_answer(by_id["scope1"], 1, report),
        _scope_answer(by_id["scope2"], 2, report),
        _scope_answer(by_id["scope3"], 3, report),
        _method_answer(by_id["method"], report),
        _assurance_answer(by_id["assurance"]),
        _target_answer(by_id["target"]),
        _tax_answer(by_id["carbon_tax"], report),
        _peer_answer(by_id["peers"], examples),
    ]
    open_count = sum(a.status == "needs_input" for a in answers)
    return ok(
        {
            "answers": [a.model_dump() for a in answers],
            "needs_input": [a.question_id for a in answers if a.status == "needs_input"],
            "required_disclosures": report.get("required_disclosures", []),
        },
        f"{len(answers) - open_count} of {len(answers)} questions drafted from the report; "
        f"{open_count} need your input. Review every answer before sending it.",
    )


__all__ = ["QUESTIONS", "Answer", "Question", "draft_questionnaire", "peer_lines"]
