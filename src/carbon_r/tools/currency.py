"""`convert_currency` - an amount in one currency in another, at the spend-date rate.

The multiplication is Python on `Decimal` (CLAUDE.md rule 1); the model never converts. The
rate comes from Frankfurter's ECB reference rates, pinned with `providers=ecb`. Frankfurter's
own documentation recommends naming a provider rather than taking its blended default when
the figure has to be checked against a publication, and the blend "can shift slightly as new
data comes in". The ECB series is also what a person can re-read afterwards. See
docs/SOURCES.md section 19.

What travels with every conversion, so the figure can be re-derived by hand (rule 2): the
amount, both currencies, the rate, the date the rate is FOR, the date that was asked for, the
provider and the URL. ECB rates are published on working days, so a weekend spend is
converted at the previous working day's rate. That is a substitution, and it is stated:
`rate_date` differs from `requested_date` and `rate_date_differs` is true. A rate more than
MAX_RATE_AGE_DAYS before the requested date is refused rather than used (rule 7).

Reference rates are mid rates, not the rate a bank or card charged. Using one is a
disclosed approximation: the result says so.

There is no fallback to another source. If Frankfurter cannot answer, the result is an
error, and the agent asks the user for the amount in the currency of the factor.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation

import httpx

from carbon_r.tools.base import ToolResult, error, no_results, ok

BASE_URL = "https://api.frankfurter.dev/v2/rate"
PROVIDER = "ecb"
PROVIDER_NAME = "European Central Bank euro reference rates, via Frankfurter"

# Frankfurter looks back up to 14 days; a spend converted at a rate a fortnight old is not
# "the spend-date rate". A long weekend plus a holiday is under a week.
MAX_RATE_AGE_DAYS = 7
TIMEOUT_SECONDS = 15.0

_CURRENCY = re.compile(r"^[A-Za-z]{3}$")

# (url) -> (http status, body text). Injectable so tests need no network.
Getter = Callable[[str], tuple[int, str]]


def _http_get(url: str) -> tuple[int, str]:
    response = httpx.get(url, timeout=TIMEOUT_SECONDS)
    return response.status_code, response.text


def rate_url(from_currency: str, to_currency: str, on: date) -> str:
    return (
        f"{BASE_URL}/{from_currency.lower()}/{to_currency.lower()}"
        f"?date={on.isoformat()}&providers={PROVIDER}"
    )


def _resolve(
    amount: Decimal,
    from_currency: str,
    to_currency: str,
    requested: date,
    status: int,
    body: str,
    url: str,
) -> ToolResult:
    """Turn a response into a result. Pure - no network."""
    context = {
        "from_currency": from_currency,
        "to_currency": to_currency,
        "requested_date": requested.isoformat(),
        "url": url,
    }
    if status in (404, 422):
        return no_results(
            f"Frankfurter has no {from_currency}->{to_currency} reference rate for "
            f"{requested.isoformat()} (HTTP {status}). Ask the user for the amount in "
            f"{to_currency}.",
            context | {"http_status": status},
        )
    if status != 200:
        return error(f"Frankfurter returned HTTP {status} for {url}.")

    try:
        payload = json.loads(body, parse_float=Decimal)
        rate = Decimal(str(payload["rate"]))
        rate_date = date.fromisoformat(payload["date"])
    except (ValueError, KeyError, InvalidOperation, TypeError):
        return error(f"Frankfurter's response could not be read as a rate: {body[:200]!r}")
    if rate <= 0:
        return error(f"Frankfurter returned a non-positive rate ({rate}).")

    age = (requested - rate_date).days
    if age < 0 or age > MAX_RATE_AGE_DAYS:
        return no_results(
            f"The nearest {from_currency}->{to_currency} reference rate is dated "
            f"{rate_date.isoformat()}, {age} days from the requested "
            f"{requested.isoformat()}; that is outside the {MAX_RATE_AGE_DAYS}-day limit, so "
            f"it is not used. Ask the user for the amount in {to_currency}.",
            context | {"rate_date": rate_date.isoformat(), "age_days": age},
        )

    converted = amount * rate  # exact: Decimal times Decimal, no rounding applied here
    differs = rate_date != requested
    note = (
        f" The rate is for {rate_date.isoformat()}, the last working day before the spend "
        f"date {requested.isoformat()}."
        if differs
        else ""
    )
    return ok(
        context
        | {
            "amount": str(amount),
            "rate": str(rate),
            "rate_date": rate_date.isoformat(),
            "rate_date_differs": differs,
            "converted_amount": str(converted),
            "provider": PROVIDER_NAME,
            "mid_rate_note": "A reference mid rate, not the rate a bank or card charged.",
        },
        f"{amount} {from_currency} = {converted} {to_currency} at {rate} "
        f"({PROVIDER_NAME}, rate dated {rate_date.isoformat()}).{note} A reference mid rate, "
        "not the rate a bank or card charged.",
    )


def convert_currency(
    amount: Decimal,
    from_currency: str,
    to_currency: str,
    on: date,
    *,
    get: Getter | None = None,
) -> ToolResult:
    """`amount` of `from_currency` in `to_currency`, at the reference rate for `on`."""
    if not (_CURRENCY.match(from_currency) and _CURRENCY.match(to_currency)):
        return error("Currency codes must be three letters, e.g. SGD, USD.")
    from_currency, to_currency = from_currency.upper(), to_currency.upper()
    if amount < 0:
        return error("Cannot convert a negative amount.")

    if from_currency == to_currency:
        return ok(
            {
                "from_currency": from_currency,
                "to_currency": to_currency,
                "requested_date": on.isoformat(),
                "amount": str(amount),
                "rate": "1",
                "rate_date": on.isoformat(),
                "rate_date_differs": False,
                "converted_amount": str(amount),
                "provider": "none: same currency",
            },
            f"{amount} {from_currency} is already in {to_currency}; no conversion applied.",
        )

    url = rate_url(from_currency, to_currency, on)
    try:
        status, body = (get or _http_get)(url)
    except httpx.HTTPError as exc:
        return error(f"Could not reach Frankfurter ({exc.__class__.__name__}). No rate is used.")
    return _resolve(amount, from_currency, to_currency, on, status, body, url)


__all__ = ["MAX_RATE_AGE_DAYS", "convert_currency", "rate_url"]
