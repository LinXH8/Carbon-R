"""`convert_currency`: the multiplication, the rate date, and the refusals. No network."""

from datetime import date
from decimal import Decimal

from carbon_r.tools.currency import MAX_RATE_AGE_DAYS, convert_currency, rate_url


def reply(rate_date: str, rate: str = "0.74146", status: int = 200):
    body = f'{{"date":"{rate_date}","base":"SGD","quote":"USD","rate":{rate}}}'
    return lambda url: (status, body)


def test_the_conversion_is_exact_decimal_arithmetic():
    result = convert_currency(
        Decimal("1000.00"), "SGD", "USD", date(2024, 5, 15), get=reply("2024-05-15")
    )
    assert result.status == "ok"
    assert result.data["converted_amount"] == str(Decimal("1000.00") * Decimal("0.74146"))
    assert result.data["rate"] == "0.74146"


def test_the_rate_the_date_and_the_provider_travel_with_the_result():
    result = convert_currency(
        Decimal("10"), "sgd", "usd", date(2024, 5, 15), get=reply("2024-05-15")
    )
    assert result.data["rate_date"] == "2024-05-15"
    assert result.data["requested_date"] == "2024-05-15"
    assert "providers=ecb" in result.data["url"]
    assert "European Central Bank" in result.data["provider"]
    assert result.data["rate_date_differs"] is False


def test_a_weekend_spend_uses_the_previous_working_day_and_says_so():
    result = convert_currency(
        Decimal("10"), "SGD", "USD", date(2024, 5, 18), get=reply("2024-05-17")
    )
    assert result.status == "ok"
    assert result.data["rate_date_differs"] is True
    assert "last working day" in result.message


def test_a_stale_rate_is_refused_not_used():
    stale = f"2024-05-{18 - MAX_RATE_AGE_DAYS - 1:02d}"
    result = convert_currency(Decimal("10"), "SGD", "USD", date(2024, 5, 18), get=reply(stale))
    assert result.status == "no_results"


def test_a_rate_dated_after_the_spend_is_refused():
    result = convert_currency(
        Decimal("10"), "SGD", "USD", date(2024, 5, 15), get=reply("2024-05-16")
    )
    assert result.status == "no_results"


def test_no_rate_for_a_pair_is_a_no_results_not_a_guess():
    result = convert_currency(
        Decimal("10"), "SGD", "XXX", date(2024, 5, 15), get=lambda url: (422, "{}")
    )
    assert result.status == "no_results"


def test_a_server_failure_is_an_error():
    result = convert_currency(
        Decimal("10"), "SGD", "USD", date(2024, 5, 15), get=lambda u: (500, "")
    )
    assert result.status == "error"


def test_an_unreadable_body_is_an_error_not_a_zero_rate():
    result = convert_currency(
        Decimal("10"), "SGD", "USD", date(2024, 5, 15), get=lambda u: (200, "<html>")
    )
    assert result.status == "error"


def test_a_non_positive_rate_is_an_error():
    result = convert_currency(
        Decimal("10"), "SGD", "USD", date(2024, 5, 15), get=reply("2024-05-15", rate="0")
    )
    assert result.status == "error"


def test_the_same_currency_needs_no_rate_and_makes_no_request():
    def boom(url):
        raise AssertionError("no request expected")

    result = convert_currency(Decimal("10"), "USD", "USD", date(2024, 5, 15), get=boom)
    assert result.status == "ok" and result.data["converted_amount"] == "10"


def test_bad_input_is_an_error():
    assert convert_currency(Decimal("1"), "SG", "USD", date(2024, 5, 15)).status == "error"
    assert convert_currency(Decimal("-1"), "SGD", "USD", date(2024, 5, 15)).status == "error"


def test_the_url_names_the_pair_the_date_and_the_ecb_provider():
    assert rate_url("SGD", "USD", date(2024, 5, 15)) == (
        "https://api.frankfurter.dev/v2/rate/sgd/usd?date=2024-05-15&providers=ecb"
    )
