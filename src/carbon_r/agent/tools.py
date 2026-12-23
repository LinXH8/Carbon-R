"""The six tools as the agent sees them: handles in, `{status, data, message}` out.

A thin layer over `carbon_r.tools.*`, and every bit of thinness is deliberate - the
arithmetic, the SQL and the vision call stay where they are. What this layer adds is:

1. **Address by id, never by path.** `extract_from_document` takes a `document_id` that
   must already be in the session. There is no tool argument that can name a file on
   disk, so a model (or a prompt injected into a document) cannot ask for /etc/passwd.
2. **Handles instead of values.** A looked-up factor is stored and named `factor_1`; each
   measurable quantity on a document is stored and named `act_1`, `act_2`; the calculation
   reads both back from the session. See `toolspec.py`.
3. **One failure shape.** An unknown tool, unparseable arguments, arguments that fail
   validation and a tool that genuinely found nothing all come back as a `ToolResult`.
   The loop never sees an exception, so a bad model turn costs a turn, not the request.

The implementations are injected rather than imported at call time, so the loop can be
tested end to end with no API key, no database and no network.

`search_methodology` (Tier 2 Block 4), `search_peer_disclosures` and `lookup_peer_disclosure`
(its Part B) are passed through untouched: they create no handle, because nothing they
return may enter a calculation. A verified peer figure is a figure to state, not an input.

What changed in Tier 2 Block 1: there is no longer a single activity per document, and no
`ACTIVITY_UNIT` constant. A document yields a list of activities, each with its own unit,
and `calculate_emissions` takes a list of (activity, factor) pairs so the total is summed
in Python rather than by the model.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from carbon_r.agent.prompt import render_disclosures
from carbon_r.agent.session import Session
from carbon_r.agent.toolspec import (
    ARG_MODELS,
    AllocateScope3Args,
    BuildReportArgs,
    CalculateArgs,
    DraftQuestionnaireArgs,
    ExtractArgs,
    LookupFactorArgs,
    LookupPeerDisclosureArgs,
    MatchSpendItemArgs,
    SearchMethodologyArgs,
    SearchPeerDisclosuresArgs,
)
from carbon_r.report_log import save_report as _save_report
from carbon_r.spend_log import record_spend_item as _record_spend_item
from carbon_r.tools.base import ToolResult, error, ok
from carbon_r.tools.calculate import calculate_emissions as _calculate_emissions
from carbon_r.tools.company_year import allocate_scope3 as _allocate_scope3
from carbon_r.tools.extract import extract_from_document as _extract_from_document
from carbon_r.tools.factor_suggest import confirm_factor_category as _confirm_factor_category
from carbon_r.tools.factor_suggest import suggest_factor_categories as _suggest_factor_categories
from carbon_r.tools.factors import lookup_emission_factor as _lookup_emission_factor
from carbon_r.tools.methodology import search_methodology as _search_methodology
from carbon_r.tools.peer import search_peer_disclosures as _search_peer_disclosures
from carbon_r.tools.peer_figures import lookup_peer_disclosure as _lookup_peer_disclosure
from carbon_r.tools.peer_figures import year_named_in
from carbon_r.tools.questionnaire import draft_questionnaire as _draft_questionnaire
from carbon_r.tools.report import build_report as _build_report
from carbon_r.tools.spend import spend_activity as _spend_activity

# The `document_id` a spend item's activity carries, so a calculation over it has a source
# to name where an uploaded document would have one.
SPEND_SOURCE_ID = "spend_item"


def _reading_flags(readings: list[dict]) -> dict[str, bool]:
    """The disclosure flags a set of readings contributes (see DISCLOSURE_SENTENCES)."""
    return {
        "read_on_retry": any(r.get("changed_on_retry") for r in readings),
        "inconsistent_reading": any(r.get("inconsistent") for r in readings),
    }


class Toolkit:
    """The tools bound to one session. One instance per request; cheap to build."""

    def __init__(
        self,
        session: Session,
        *,
        extract: Callable[..., ToolResult] = _extract_from_document,
        lookup: Callable[..., ToolResult] = _lookup_emission_factor,
        calculate: Callable[..., ToolResult] = _calculate_emissions,
        search: Callable[..., ToolResult] = _search_methodology,
        search_peers: Callable[..., ToolResult] = _search_peer_disclosures,
        lookup_peers: Callable[..., ToolResult] = _lookup_peer_disclosure,
        suggest: Callable[..., ToolResult] = _suggest_factor_categories,
        confirm: Callable[..., ToolResult] = _confirm_factor_category,
        spend: Callable[..., ToolResult] = _spend_activity,
        allocate: Callable[..., ToolResult] = _allocate_scope3,
        log_spend: Callable[..., ToolResult] = _record_spend_item,
        report: Callable[..., ToolResult] = _build_report,
        save_report: Callable[..., ToolResult] = _save_report,
        questionnaire: Callable[..., ToolResult] = _draft_questionnaire,
    ) -> None:
        self.session = session
        self._extract = extract
        self._lookup = lookup
        self._calculate = calculate
        self._search = search
        self._search_peers = search_peers
        self._lookup_peers = lookup_peers
        self._suggest = suggest
        self._confirm = confirm
        self._spend = spend
        self._allocate = allocate
        self._log_spend = log_spend
        self._report = report
        self._save_report = save_report
        self._questionnaire = questionnaire

    # --- dispatch ----------------------------------------------------------------

    def dispatch(self, name: str, arguments: str) -> ToolResult:
        """Run one tool call from the model. Never raises; always records the result."""
        result = self._dispatch(name, arguments)
        self.session.record(name, result)
        return result

    def _dispatch(self, name: str, arguments: str) -> ToolResult:
        model = ARG_MODELS.get(name)
        if model is None:
            return error(f"No tool named {name!r}. Available tools: {', '.join(ARG_MODELS)}.")

        try:
            payload = json.loads(arguments or "{}")
        except json.JSONDecodeError as exc:
            return error(f"Arguments for {name} were not valid JSON: {exc}.")
        if not isinstance(payload, dict):
            return error(
                f"Arguments for {name} must be a JSON object, got {type(payload).__name__}."
            )

        try:
            args = model.model_validate(payload)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
                for e in exc.errors()
            )
            return error(f"Arguments for {name} are not valid ({problems}).")

        handler = {
            "extract_from_document": self.extract_from_document,
            "lookup_emission_factor": self.lookup_emission_factor,
            "calculate_emissions": self.calculate_emissions,
            "search_methodology": self.search_methodology,
            "search_peer_disclosures": self.search_peer_disclosures,
            "lookup_peer_disclosure": self.lookup_peer_disclosure,
            "match_spend_item": self.match_spend_item,
            "allocate_scope3": self.allocate_scope3,
            "build_report": self.build_report,
            "draft_questionnaire": self.draft_questionnaire,
        }[name]
        return handler(args)  # type: ignore[arg-type]

    # --- the tools ---------------------------------------------------------------

    def extract_from_document(self, args: ExtractArgs) -> ToolResult:
        """Read an uploaded document. Cached per document: one page, one vision call."""
        document = self.session.known_document(args.document_id)
        if document is None:
            known = ", ".join(self.session.documents) or "none"
            return error(
                f"No document {args.document_id!r} in this session. Uploaded documents: {known}."
            )

        cached = self.session.readings.get(args.document_id)
        if cached is not None:
            return ok(cached, f"{document.filename} has already been read in this session.")

        result = self._extract(document.path)
        if result.status != "ok" or result.data is None:
            return result

        # Store each activity under its own handle, so a calculation can name one line.
        stored: list[dict] = []
        for activity in result.data.get("activities", []):
            handle = self.session.next_handle("act")
            entry = activity | {"activity_ref": handle, "document_id": args.document_id}
            self.session.activities[handle] = entry
            stored.append(entry)

        trimmed = {
            "document_id": args.document_id,
            "filename": document.filename,
            "document_kind": result.data.get("document_kind"),
            "normalised": result.data["normalised"],
            "activities": stored,
            "field_problems": result.data["field_problems"],
            "consistency_flags": result.data["consistency_flags"],
            "changed_on_retry": result.data.get("changed_on_retry", []),
            "inconsistent": result.data.get("inconsistent", False),
        }
        trimmed["required_disclosures"] = render_disclosures(_reading_flags([trimmed]))
        self.session.readings[args.document_id] = trimmed

        hints: list[str] = []
        if trimmed["document_kind"] == "purchase_ledger":
            hints.append(self._ledger_hint(trimmed["normalised"], args.document_id))
        elif stored:
            # Each activity names its own year: a bill split across 31 December carries two,
            # and a single document-level year would send both halves to one factor.
            named = ", ".join(
                f"{a['activity_ref']} = {a['amount']} {a['unit']} of {a['kind']}"
                + (f" in {a['factor_year']}" if a.get("factor_year") else " (year not read)")
                for a in stored
            )
            hints.append(f"Activities: {named}.")
            years = sorted({a["factor_year"] for a in stored if a.get("factor_year")})
            if len(years) > 1:
                hints.append(
                    "The period crosses a year boundary, so the activity was split by days: "
                    f"look up one factor per year ({', '.join(map(str, years))})."
                )
        else:
            hints.append(
                "No measurable activity was read from this page, so there is nothing to "
                "calculate. Report that and ask the user."
            )
        return ok(trimmed, " ".join([result.message, *hints]))

    @staticmethod
    def _ledger_hint(normalised: dict, document_id: str | None = None) -> str:
        """What to do with a purchase ledger's rows. They are not activities yet: each needs
        categorising by `match_spend_item`, which may put it back to the user."""
        rows = normalised.get("rows") or []
        if not rows:
            return (
                "No purchase rows were read from this ledger, so there is nothing to "
                "categorise. Report that and ask the user."
            )
        listing = "; ".join(
            f"{i}) {r['spent_on']} | {r['description']} | {r['amount']} {r['currency']}"
            for i, r in enumerate(rows, start=1)
        )
        return (
            f"{len(rows)} purchase row(s): {listing}. Call match_spend_item once per row, with "
            "the description, amount, currency and date exactly as listed here, "
            f"document_id {document_id!r} (so the report can cite this ledger) and "
            "confirmed_category left out, then show the user each row's suggested categories "
            "and let THEM choose. Only after the user has chosen do you call match_spend_item "
            "again with their choice, and then pass every confirmed row's activity_ref and "
            "factor_ref to ONE calculate_emissions call. A row the user has not confirmed is not "
            "in the total: list each one and say so. Never add the amounts yourself."
        )

    def lookup_emission_factor(self, args: LookupFactorArgs) -> ToolResult:
        """Exact SQL, full citation, and a handle the calculation can refer to."""
        result = self._lookup(args.category, args.unit, args.year)
        if result.status != "ok" or result.data is None:
            return result

        handle = self.session.next_handle("factor")
        self.session.factors[handle] = result.data["factor"]
        return ok(
            result.data | {"factor_ref": handle},
            f"{result.message} Stored as {handle}; pass it to calculate_emissions.",
        )

    def calculate_emissions(self, args: CalculateArgs) -> ToolResult:
        """Figures from stored activities and stored factors. No value crosses the model.

        Unresolvable handles are reported together, before any calculation is attempted:
        the model gets one message naming every bad reference rather than discovering them
        one turn at a time. If any handle is bad, nothing is calculated - the same
        all-or-nothing rule `tools/calculate.py` applies to the arithmetic itself, for the
        same reason (a total over the lines that happened to resolve would be quietly
        short).
        """
        if not args.pairs:
            return error(
                "No pairs were given. Pass one activity_ref and one factor_ref per "
                "activity found on the document."
            )

        problems: list[str] = []
        pairs: list[dict] = []
        for index, pair in enumerate(args.pairs, start=1):
            activity = self.session.activities.get(pair.activity_ref)
            if activity is None:
                known = ", ".join(self.session.activities) or "none"
                problems.append(
                    f"line {index}: no activity {pair.activity_ref!r} in this session "
                    f"(known: {known}) - call extract_from_document first; the quantity "
                    f"comes from the reading, not from you"
                )
            factor = self.session.factors.get(pair.factor_ref)
            if factor is None:
                known = ", ".join(self.session.factors) or "none"
                problems.append(
                    f"line {index}: no factor {pair.factor_ref!r} in this session "
                    f"(known: {known}) - call lookup_emission_factor first"
                )
            if activity is None or factor is None:
                continue
            # Only the Activity's own fields; the handle and document_id are bookkeeping
            # this layer added and `Activity` forbids extras.
            pairs.append(
                {
                    "activity": {
                        key: value
                        for key, value in activity.items()
                        if key not in ("activity_ref", "document_id")
                    },
                    "factor": factor,
                }
            )

        if problems:
            return error(
                f"No figure was produced: {len(problems)} handle(s) could not be resolved. "
                + " | ".join(problems)
                + "."
            )

        result = self._calculate(pairs=pairs)
        if result.status != "ok" or result.data is None:
            return result

        handle = self.session.next_handle("calc")
        document_ids = sorted(
            {self.session.activities[pair.activity_ref]["document_id"] for pair in args.pairs}
        )
        # A figure is no more certain than the readings behind it: their retry and
        # consistency disclosures travel with it, so the page shows them beside the figure.
        flags = result.data["disclosures"] | _reading_flags(
            [self.session.readings[d] for d in document_ids if d in self.session.readings]
        )
        data = result.data | {
            "disclosures": flags,
            "calculation_ref": handle,
            "document_ids": document_ids,
            "activity_refs": [pair.activity_ref for pair in args.pairs],
            "factor_refs": [pair.factor_ref for pair in args.pairs],
            # The sentences this result must carry, rendered in one place so the wording
            # cannot drift between tools (CLAUDE.md rule 7).
            "required_disclosures": render_disclosures(flags),
        }
        self.session.calculations[handle] = data
        return ok(data, result.message)

    def search_methodology(self, args: SearchMethodologyArgs) -> ToolResult:
        """GHG Protocol passages, or an honest no_results. No handle: never an input."""
        return self._search(args.question, args.source_id)

    def _asked_year(self, report_year: int | None) -> tuple[int | None, str]:
        """The report_year to apply, and a note when the model's was dropped: a year the
        user's question does not name is not applied (Tier 3 Block 1, follow-up 6), so the
        lookup returns every year held, each figure with its own period."""
        if report_year is None:
            return None, ""
        question = self.session.user_messages[-1] if self.session.user_messages else ""
        if year_named_in(question, report_year):
            return report_year, ""
        return None, (
            f"\n(report_year {report_year} was not applied: the question names no such year, "
            "so every year held is returned; state each figure's own period.)"
        )

    def search_peer_disclosures(self, args: SearchPeerDisclosuresArgs) -> ToolResult:
        """Peer-report passages, or an honest no_results. No handle: never an input."""
        report_year, note = self._asked_year(args.report_year)
        result = self._search_peers(
            args.question,
            company=args.company,
            sector=args.sector,
            report_year=report_year,
        )
        return result.model_copy(update={"message": result.message + note}) if note else result

    def lookup_peer_disclosure(self, args: LookupPeerDisclosureArgs) -> ToolResult:
        """Verified peer figures, as printed, or an honest no_results. No handle."""
        report_year, note = self._asked_year(args.report_year)
        result = self._lookup_peers(
            args.company,
            args.scope,
            method=args.method,
            scope3_category=args.scope3_category,
            report_year=report_year,
        )
        return result.model_copy(update={"message": result.message + note}) if note else result

    def _ledger_of_row(
        self, args: MatchSpendItemArgs, amount: Decimal, spent_on: date
    ) -> tuple[str | None, ToolResult | None]:
        """The purchase ledger a spend row was read from, found by the rows themselves.

        The report cites a spend line's ledger, so that citation cannot depend on the model
        remembering an argument. The row (description, amount, currency, date) is looked for in
        the ledgers this session read: found in exactly one, the code supplies it when
        `document_id` was left out; named by the model but not holding the row, or found in
        several with none named, it is refused. A row found in none is a spend the user typed,
        and has no document."""
        wanted = (
            " ".join(args.description.split()).casefold(),
            amount,
            args.currency.upper(),
            spent_on,
        )
        holders: list[str] = []
        for document_id, reading in self.session.readings.items():
            if reading.get("document_kind") != "purchase_ledger":
                continue
            rows = (reading.get("normalised") or {}).get("rows") or []
            if any(self._row_key(row) == wanted for row in rows):
                holders.append(document_id)

        given = args.document_id
        if given is not None:
            reading = self.session.readings.get(given) or {}
            if self.session.known_document(given) is None or (
                reading.get("document_kind") != "purchase_ledger"
            ):
                return None, error(
                    f"{given!r} is not a purchase ledger read in this session, so a spend "
                    "cannot cite it. Pass the id of the ledger the row came from, or leave "
                    "document_id out for a spend the user typed in the chat."
                )
            if given not in holders:
                return None, error(
                    f"No row matching this description, amount, currency and date is in "
                    f"{given!r}, so the spend cannot cite it. Pass the row exactly as the "
                    "ledger lists it, or leave document_id out if the user changed it or "
                    "typed it in the chat."
                )
            return given, None
        if len(holders) == 1:
            return holders[0], None
        if len(holders) > 1:
            return None, error(
                f"This row is in more than one ledger read in this session ({', '.join(holders)}). "
                "Pass document_id with the one it came from."
            )
        return None, None

    @staticmethod
    def _row_key(row: dict) -> tuple | None:
        """A ledger row in the form `_ledger_of_row` compares, or None if it cannot be read."""
        try:
            return (
                " ".join(str(row["description"]).split()).casefold(),
                Decimal(str(row["amount"])),
                str(row["currency"]).upper(),
                date.fromisoformat(str(row["spent_on"])),
            )
        except (KeyError, InvalidOperation, ValueError):
            return None

    def match_spend_item(self, args: MatchSpendItemArgs) -> ToolResult:
        """One purchase, categorised by the USER. Python converts; the model never does.

        Two steps, because no category enters a total unless a person confirmed it:

        1. Without `confirmed_category`: suggest up to five categories and put them to the user
           (a `no_results` that says so, with no handles). The candidates offered are kept in the
           session.
        2. With `confirmed_category`: accept it only if it was among the candidates offered for
           this description, fetch the factor by exact SQL, convert the amount to US dollars,
           and store both under handles so `calculate_emissions` can pair them.

        Every call is logged, so the log shows what was suggested and what was confirmed.
        """
        try:
            amount = Decimal(args.amount.strip())
            spent_on = date.fromisoformat(args.spent_on.strip())
        except (InvalidOperation, ValueError):
            return error(
                "The amount must be digits only (e.g. '845.50') and the date YYYY-MM-DD. "
                "Ask the user for them in that form; do not guess."
            )
        if amount < 0:
            return error("A spend amount cannot be negative.")

        source, refused = self._ledger_of_row(args, amount, spent_on)
        if refused is not None:
            return refused

        key = " ".join(args.description.split()).casefold()
        confirmed = (args.confirmed_category or "").strip() or None
        spend = None

        if confirmed is None:
            match = self._suggest(args.description)
            if match.data and match.data.get("candidates"):
                self.session.offered[key] = [c["category"] for c in match.data["candidates"]]
        else:
            offered = self.session.offered.get(key)
            if offered is None:
                return error(
                    f"No categories were suggested for {args.description!r} in this session. "
                    "Call match_spend_item without confirmed_category first, show the user the "
                    "suggestions, and pass the category they choose."
                )
            match = self._confirm(args.description, confirmed, offered)
            if match.status == "ok":
                spend = self._spend(args.description, amount, args.currency, spent_on)

        # The log never changes the answer: a failed write is ignored here.
        logged = self._log_spend(
            self.session.session_id,
            args.description,
            match,
            amount=amount,
            currency=args.currency,
            spent_on=spent_on,
            spend=spend,
            confirmed=confirmed is not None,
            document_id=source,
            document_name=self.session.documents[source].filename if source else None,
        )

        if match.status != "ok" or match.data is None:
            return match
        if spend is None or spend.status != "ok" or spend.data is None:
            return spend or error("The spend could not be converted to US dollars.")

        factor_ref = self.session.next_handle("factor")
        self.session.factors[factor_ref] = match.data["factor"]
        activity_ref = self.session.next_handle("act")
        activity = spend.data["activity"]
        self.session.activities[activity_ref] = activity | {
            "activity_ref": activity_ref,
            "document_id": SPEND_SOURCE_ID,
        }
        if logged.status == "ok" and logged.data:
            self.session.spend_item_ids[activity_ref] = logged.data["spend_item_id"]
        if source is not None:
            self.session.spend_documents[activity_ref] = source
        data = match.data | {
            "activity_ref": activity_ref,
            "factor_ref": factor_ref,
            "activity": activity,
            "fx": spend.data["fx"],
            "amount_usd": activity["amount"],
            "source_document_id": source,
        }
        cited = f" Cites ledger {source}." if source else ""
        return ok(
            data,
            f"{match.message} {spend.message} Stored as {activity_ref} and {factor_ref};{cited} "
            "pass both to calculate_emissions.",
        )

    def allocate_scope3(self, args: AllocateScope3Args) -> ToolResult:
        """A customer's share of a stored Scope 3 calculation, by the user's revenue figures."""
        calculation = self.session.calculations.get(args.calculation_ref)
        if calculation is None:
            known = ", ".join(self.session.calculations) or "none"
            return error(
                f"No calculation {args.calculation_ref!r} in this session (known: {known}) - "
                "call calculate_emissions first."
            )
        try:
            contract = Decimal(args.contract_revenue_sgd.strip())
            total = Decimal(args.total_revenue_sgd.strip())
        except InvalidOperation:
            return error(
                "Revenue must be digits only (e.g. '40000'). Ask the user for the figures as "
                "they state them; do not estimate."
            )
        result = self._allocate(
            calculation,
            contract_revenue_sgd=contract,
            total_revenue_sgd=total,
            share_source=args.share_source,
        )
        if result.status != "ok" or result.data is None:
            return result
        # What the calculation had to disclose, the allocation carries too.
        inherited = {name: True for name in result.data["inherits"]}
        return ok(
            result.data | {"required_disclosures": render_disclosures(inherited)},
            result.message,
        )

    def build_report(self, args: BuildReportArgs) -> ToolResult:
        """Every calculation in this session, as one saved report. No figure crosses the model.

        The report is built in Python from `session.calculations`; the arguments are labels.
        Saving is best-effort, like the spend log: a failed write is stated in the message and
        the report is still returned, because the user's figures do not depend on the database.
        """
        activity_documents = {
            ref: activity["document_id"]
            for ref, activity in self.session.activities.items()
            # A spend row cites the ledger it was read from (`spend_documents`); one typed in
            # the chat has no document, and its audit row is the source (`spend_item_ids`).
            if activity.get("document_id") not in (None, SPEND_SOURCE_ID)
        } | self.session.spend_documents
        document_names = {
            document_id: document.filename
            for document_id, document in self.session.documents.items()
        }
        result = self._report(
            self.session.calculations,
            activity_documents=activity_documents,
            document_names=document_names,
            spend_item_ids=self.session.spend_item_ids,
            company_name=args.company_name,
            period_start=args.period_start,
            period_end=args.period_end,
        )
        if result.status != "ok" or result.data is None:
            return result

        saved = self._save_report(self.session.session_id, result.data)
        data = result.data | {
            "saved": saved.status == "ok",
            "report_id": (saved.data or {}).get("report_id"),
            "required_disclosures": render_disclosures(result.data["disclosures"]),
        }
        self.session.report = data
        return ok(data, f"{result.message} {saved.message}")

    def draft_questionnaire(self, args: DraftQuestionnaireArgs) -> ToolResult:
        """Questionnaire answers from the session's report. Figures are inserted by code."""
        result = self._questionnaire(self.session.report, self.session.tool_payloads)
        if result.status == "ok" and result.data is not None:
            self.session.questionnaire = result.data
        return result
