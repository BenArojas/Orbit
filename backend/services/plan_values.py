"""Shared plan constants and decimal parsing."""
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def is_entry_role(role: str) -> bool:
    return role == "entry" or role.endswith("_entry")


def number(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Missing or invalid decimal value") from None
    if not result.is_finite():
        raise ValueError("Non-finite decimal value")
    return result
