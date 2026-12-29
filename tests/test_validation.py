from datetime import date

import pytest

from app.validation import format_amount, parse_amount, validate_row

TODAY = date(2026, 6, 15)


def raw(**changes):
    row = {
        "external_id": "T-1", "type": "deposit", "client_ref": "C-1",
        "currency": "USD", "amount": "100.50", "effective_date": "2026-06-15",
    }
    row.update(changes)
    return {k: v for k, v in row.items() if v is not ...}


def test_valid_row_uses_integer_minor_units():
    row, errors = validate_row(raw(), TODAY)
    assert errors == []
    assert row.amount_minor == 10050


@pytest.mark.parametrize("change", [
    {"amount": "-5"}, {"amount": "0"}, {"amount": "0.00"}, {"amount": "NaN"},
    {"amount": "1e5"}, {"amount": "1,000"}, {"amount": "1.005"}, {"amount": 100.5},
    {"amount": True}, {"amount": None}, {"amount": "٥"}, {"amount": "9" * 30},
    {"currency": "XXX"}, {"currency": ["USD"]}, {"currency": ...},
    {"effective_date": "2026-06-16"}, {"effective_date": "2026-02-30"},
    {"effective_date": "15/06/2026"}, {"effective_date": ...},
    {"external_id": ...}, {"external_id": ""}, {"client_ref": "Jane Smith"},
    {"type": "gift"}, {"type": {}}, {"type": "transfer"},
    {"type": "transfer", "to_client_ref": "C-1"}, {"to_client_ref": "C-2"},
    {"note": "extra"},
])
def test_bad_rows_are_rejected(change):
    row, errors = validate_row(raw(**change), TODAY)
    assert row is None and errors


@pytest.mark.parametrize("not_a_row", [None, 5, "text", []])
def test_non_object_rows_are_rejected(not_a_row):
    assert validate_row(not_a_row, TODAY)[0] is None


def test_all_errors_are_reported_together():
    _, errors = validate_row(raw(amount="-1", currency="USD", client_ref=None), TODAY)
    assert len(errors) == 2


def test_currency_decimals():
    assert parse_amount("500", "JPY") == 500
    with pytest.raises(ValueError):
        parse_amount("500.5", "JPY")
    assert format_amount(500, "JPY") == "500"
    assert format_amount(-5, "USD") == "-0.05"
