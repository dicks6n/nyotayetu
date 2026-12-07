"""Zambian mobile numbers. Stored as 260XXXXXXXXX; Airtel Money's API wants the 9-digit national number."""
import re

AIRTEL_PREFIXES = ("97", "77", "57")                    # Airtel Zambia
MOBILE_PREFIXES = AIRTEL_PREFIXES + ("96", "76", "95", "75")  # + MTN, Zamtel

_PATTERN = re.compile(r"^(?:\+?260|0)?(\d{9})$")


def normalize(raw) -> str:
    """'0977 123 456', '+260977123456', '977123456' -> '260977123456'. ValueError if it isn't a Zambian mobile."""
    digits = re.sub(r"[\s\-()]", "", str(raw or ""))
    m = _PATTERN.match(digits)
    if not m or m.group(1)[:2] not in MOBILE_PREFIXES:
        raise ValueError("Enter a Zambian mobile number, e.g. 0977 123 456")
    return "260" + m.group(1)


def is_airtel(number) -> bool:
    try:
        return normalize(number)[3:5] in AIRTEL_PREFIXES
    except ValueError:
        return False


def msisdn(number) -> str:
    """National 9-digit number for the Airtel API."""
    return normalize(number)[3:]


def pretty(number) -> str:
    n = normalize(number)
    return f"0{n[3:5]} {n[5:8]} {n[8:]}"
