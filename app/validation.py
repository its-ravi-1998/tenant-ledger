"""Turns one untrusted row into a clean Row, or a list of reasons why it is bad."""
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

# Supported currencies and how many decimals each one has.
CURRENCIES = {"USD": 2, "EUR": 2, "GBP": 2, "INR": 2, "JPY": 0}
TYPES = {"deposit", "withdrawal", "fee", "transfer"}
FIELDS = {
    "external_id", "type", "client_ref", "to_client_ref",
    "currency", "amount", "effective_date",
}
REF = re.compile(r"[A-Za-z0-9_-]{1,64}")  # opaque: no spaces, so not a person's name
EXTERNAL_ID = re.compile(r"[A-Za-z0-9_.:/-]{1,128}")
AMOUNT = re.compile(r"[0-9]{1,13}(\.[0-9]+)?")  # no sign, exponent, NaN or thousands comma
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


@dataclass(frozen=True)
class Row:
    external_id: str
    type: str
    client_ref: str
    to_client_ref: str | None
    currency: str
    amount_minor: int
    effective_date: str


def parse_amount(value: Any, currency: str) -> int:
    """'100.50' USD -> 10050. Raises ValueError with a readable reason."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError('amount must be a string such as "100.50" (floats lose cents)')
    text = str(value).strip()
    if not AMOUNT.fullmatch(text):
        raise ValueError("amount must be a positive plain decimal number")
    digits = CURRENCIES[currency]
    minor = Decimal(text).scaleb(digits)
    if minor != minor.to_integral_value():
        raise ValueError(f"{currency} allows at most {digits} decimal places")
    if minor <= 0:
        raise ValueError("amount must be greater than zero")
    return int(minor)


def format_amount(minor: int, currency: str) -> str:
    digits = CURRENCIES[currency]
    return f"{Decimal(minor).scaleb(-digits):.{digits}f}"


def parse_date(value: Any, today: date) -> str:
    if not isinstance(value, str) or not DATE.fullmatch(value):
        raise ValueError("effective_date must be YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("effective_date is not a real date") from None
    if parsed > today:
        raise ValueError("effective_date is in the future")
    return value


def _matches(pattern: re.Pattern, value: Any) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def validate_row(raw: Any, today: date) -> tuple[Row | None, list[str]]:
    """Collects every problem in the row, so the sender can fix it in one go."""
    if not isinstance(raw, dict):
        return None, ["row must be an object"]
    errors: list[str] = []

    if set(raw) - FIELDS:
        # Field names are not echoed: they could contain personal data.
        errors.append("row has unknown fields")
    if not _matches(EXTERNAL_ID, raw.get("external_id")):
        errors.append("external_id is missing or invalid")
    if not _matches(REF, raw.get("client_ref")):
        errors.append("client_ref is missing or invalid")

    tx_type = raw.get("type")
    if not isinstance(tx_type, str) or tx_type not in TYPES:
        errors.append("type must be deposit, withdrawal, fee or transfer")
    to_ref = raw.get("to_client_ref")
    if tx_type == "transfer":
        if not _matches(REF, to_ref):
            errors.append("transfer needs a valid to_client_ref")
        elif to_ref == raw.get("client_ref"):
            errors.append("cannot transfer to the same client")
    elif to_ref is not None:
        errors.append("to_client_ref is only allowed on a transfer")

    amount_minor = 0
    currency = raw.get("currency")
    if not isinstance(currency, str) or currency not in CURRENCIES:
        errors.append("currency is missing or not supported")
    else:
        try:
            amount_minor = parse_amount(raw.get("amount"), currency)
        except ValueError as exc:
            errors.append(str(exc))

    effective_date = ""
    try:
        effective_date = parse_date(raw.get("effective_date"), today)
    except ValueError as exc:
        errors.append(str(exc))

    if errors:
        return None, errors
    return Row(
        raw["external_id"], tx_type, raw["client_ref"], to_ref,
        currency, amount_minor, effective_date,
    ), []
