"""Number grounding for narration.

Every number a script says out loud must be traceable to the facts block.
:func:`allowed_numbers` collects the legitimate variants of every number in the
facts (raw, 0/1/2 decimals, percent forms, money forms and the numbers found in
date strings); :func:`check_numbers` returns the numbers in a text that are not
among them.

Small counts (0-10), years (1900-2100) and ordinals ("1st") are always allowed:
they are structure ("3 beats", "in 2024", "the 2nd try"), not claims.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

#: A number as written: optional sign and currency, digits, decimals, commas
#: and one unit suffix.  The lookarounds keep it out of identifiers (AAPL2).
_NUMBER_RE = re.compile(
    r"(?<![\w.])-?\$?(?:\d[\d,]*(?<=\d)(?:\.\d+)?|\.\d+)(?:%|st|nd|rd|th)?(?!\w)",
    re.IGNORECASE,
)
_ORDINAL_RE = re.compile(r"(?:st|nd|rd|th)$", re.IGNORECASE)
_DECIMALS = (0, 1, 2)


def _canon(token: str) -> str:
    """Canonical key: no currency, no commas, no trailing zeros, ``%`` kept."""
    text = str(token).strip()
    percent = text.endswith("%")
    if percent:
        text = text[:-1]
    text = _ORDINAL_RE.sub("", text)
    text = text.replace("$", "").replace(",", "").strip()
    if not text:
        return ""
    try:
        value = Decimal(text)
    except InvalidOperation:
        return ""
    text = format(value.normalize(), "f")
    if text == "-0":
        text = "0"
    return text + ("%" if percent else "")


def numbers_in(text: str) -> list[str]:
    """Every numeric token in *text*, in order, exactly as written."""
    return [match.group(0) for match in _NUMBER_RE.finditer(str(text or ""))]


def _add_number(value: float, out: set[str]) -> None:
    """All legitimate spellings of one fact number."""
    if not math.isfinite(value):
        return
    for signed in (value, abs(value)):
        out.add(_canon(repr(signed)))
        for digits in _DECIMALS:
            out.add(_canon(f"{signed:.{digits}f}"))
        scaled = signed * 100.0
        for digits in _DECIMALS:
            text = _canon(f"{scaled:.{digits}f}")
            out.add(text)
            out.add(text + "%")


def _add_text(text: str, out: set[str]) -> None:
    for token in numbers_in(text):
        canon = _canon(token)
        if not canon:
            continue
        out.add(canon)
        if canon.endswith("%"):
            out.add(canon[:-1])


def _collect(value: Any, out: set[str]) -> None:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, (int, float, Decimal)):
        _add_number(float(value), out)
    elif isinstance(value, str):
        _add_text(value, out)
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, out)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _collect(item, out)


def allowed_numbers(facts: dict) -> set[str]:
    """Every legitimate numeric variant in *facts*, canonicalised as strings."""
    out: set[str] = set()
    _collect(facts, out)
    return out


def _is_always_allowed(token: str) -> bool:
    if _ORDINAL_RE.search(token):
        return True
    canon = _canon(token)
    if not canon or canon.endswith("%"):
        return False
    try:
        value = Decimal(canon)
    except InvalidOperation:
        return False
    if value != value.to_integral_value():
        return False
    number = int(value)
    return 0 <= number <= 10 or 1900 <= number <= 2100


def check_numbers(text: str, allowed: set[str]) -> list[str]:
    """Numbers in *text* that are not in *allowed*; unique, in order."""
    allowed = set(allowed or ())
    offenders: list[str] = []
    seen: set[str] = set()
    for token in numbers_in(text):
        if token in seen:
            continue
        seen.add(token)
        if _is_always_allowed(token):
            continue
        if _canon(token) in allowed:
            continue
        offenders.append(token)
    return offenders
