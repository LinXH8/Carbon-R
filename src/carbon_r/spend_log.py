"""The spend-item audit log: one row per spend description the app tried to categorise.

`build_row` is pure: it turns the results of `match_factor_category` (and, when there was
one, `spend_activity`) into the row. `record_spend_item` writes it. The app calls
`record_spend_item` when a user's turn runs the matching tool; evals call the tools
directly and never write here, so the log holds real use only (migration 0012).

An audit log must not stop an answer: a failed write is reported to the caller as a
`ToolResult` error and the caller carries on with the figure it already has.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from carbon_r.config import get_settings
from carbon_r.db import DatabaseNotConfiguredError, connect
from carbon_r.rag.embed import configured_model
from carbon_r.tools.base import ToolResult, error, ok

INSERT = """
insert into spend_items (
    session_id, description, amount, currency, spent_on,
    fx_rate, fx_rate_date, fx_provider, amount_usd,
    status, refusal_level, chosen_category, category_unit, category_year,
    confidence, reasoning, candidates, embedding_model, judge_model, thresholds_frozen,
    suggestions, needs_to_know, document_id, document_name
) values (
    %(session_id)s, %(description)s, %(amount)s, %(currency)s, %(spent_on)s,
    %(fx_rate)s, %(fx_rate_date)s, %(fx_provider)s, %(amount_usd)s,
    %(status)s, %(refusal_level)s, %(chosen_category)s, %(category_unit)s, %(category_year)s,
    %(confidence)s, %(reasoning)s, %(candidates)s, %(embedding_model)s, %(judge_model)s,
    %(thresholds_frozen)s, %(suggestions)s, %(needs_to_know)s, %(document_id)s, %(document_name)s
)
returning id
"""


def build_row(
    session_id: str,
    description: str,
    match: ToolResult,
    *,
    amount: Decimal | None = None,
    currency: str | None = None,
    spent_on: date | None = None,
    spend: ToolResult | None = None,
    confirmed: bool = False,
    document_id: str | None = None,
    document_name: str | None = None,
    embedding_model: str | None = None,
    judge_model: str | None = None,
) -> dict[str, Any]:
    """The log row for one matching attempt. Pure. `spend` is the `spend_activity` result.

    Three outcomes: `confirmed` (the user chose a category and a factor was fetched),
    `suggested` (categories were put to the user, nothing chosen yet), and `needs_category`
    (nothing could be suggested). `matched` is the earlier design's status and is no longer
    written."""
    data = match.data or {}
    fx = (spend.data or {}).get("fx") if spend is not None and spend.status == "ok" else None
    matched = match.status == "ok"
    factor = data.get("factor") or {}
    candidates = data.get("candidates")
    suggestions = data.get("suggestions")
    if matched:
        status = "confirmed"
    elif suggestions:
        status = "suggested"
    else:
        status = "needs_category"

    row: dict[str, Any] = {
        "session_id": session_id,
        "description": description,
        "amount": amount,
        "currency": currency.upper() if currency else None,
        "spent_on": spent_on,
        "fx_rate": Decimal(fx["rate"]) if fx else None,
        "fx_rate_date": date.fromisoformat(fx["rate_date"]) if fx else None,
        "fx_provider": fx["provider"] if fx else None,
        "amount_usd": Decimal(fx["converted_amount"]) if fx else None,
        "status": status,
        "refusal_level": "declined" if status == "needs_category" else None,
        "chosen_category": data.get("chosen_category") if matched else None,
        "category_unit": factor.get("unit") if matched else None,
        "category_year": factor.get("year_used") if matched else None,
        "confidence": None,
        "reasoning": data.get("judge_reasoning"),
        "candidates": Jsonb(candidates) if candidates is not None else None,
        "embedding_model": embedding_model,
        "judge_model": judge_model,
        "thresholds_frozen": None,
        "suggestions": Jsonb(suggestions) if suggestions else None,
        "needs_to_know": data.get("needs_to_know"),
        # The ledger the row was read from; null for a spend typed in the chat.
        "document_id": document_id,
        "document_name": document_name,
    }
    return row


def record_spend_item(
    session_id: str, description: str, match: ToolResult, **context: Any
) -> ToolResult:
    """Write one log row. Never raises; the caller's answer does not depend on the log."""
    if match.status == "error":
        return error("Not logged: the match itself failed, so there is no choice to record.")
    try:
        row = build_row(
            session_id,
            description,
            match,
            embedding_model=context.pop("embedding_model", None) or _embedding_model(),
            judge_model=context.pop("judge_model", None) or get_settings().openai_model,
            **context,
        )
        with connect() as conn:
            (item_id,) = conn.execute(INSERT, row).fetchone()
    except (DatabaseNotConfiguredError, psycopg.Error) as exc:
        return error(f"The spend item was not logged: {exc}")
    return ok({"spend_item_id": item_id}, f"Logged spend item {item_id} for review.")


def _embedding_model() -> str | None:
    try:
        return configured_model()
    except Exception:  # an unset model is recorded as null, not a reason to lose the row
        return None


__all__ = ["build_row", "record_spend_item"]
