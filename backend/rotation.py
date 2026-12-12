"""Pure helpers for configuring and calculating a chore rotation."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from datetime import date, datetime, timedelta

MAX_ROSTER_SIZE = 20
MAX_NAME_LENGTH = 64


def parse_roster(raw: str) -> tuple[str, ...]:
    """Parse a comma-separated roster of names.

    An empty or whitespace-only value clears the roster. Names are stripped of
    surrounding whitespace and normalized to NFC. Empty entries, duplicate
    names (ignoring case), markup delimiters, and control/format characters
    raise ``ValueError``. The limits are deliberately enforced here so the
    storage/API caller gets the same validation as any other caller.
    """
    if not isinstance(raw, str):
        raise TypeError("roster must be text")
    if any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        for char in raw
    ):
        raise ValueError("control characters are not allowed in names")
    if not raw.strip():
        return ()

    parts = raw.split(",")
    if len(parts) > MAX_ROSTER_SIZE:
        raise ValueError(f"roster cannot contain more than {MAX_ROSTER_SIZE} names")

    names: list[str] = []
    seen: set[str] = set()
    for part in parts:
        name = unicodedata.normalize("NFC", part.strip())
        if not name:
            raise ValueError("roster cannot contain an empty name")
        if len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"each name must be at most {MAX_NAME_LENGTH} characters")
        if "<" in name or ">" in name:
            raise ValueError("markup delimiters are not allowed in names")
        if any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in name):
            raise ValueError("control characters are not allowed in names")

        key = name.casefold()
        if key in seen:
            raise ValueError("roster names must be unique")
        seen.add(key)
        names.append(name)

    return tuple(names)


def assignee(
    pickup_date: date,
    anchor: date,
    names: Sequence[str],
    *,
    holiday_shift_days: int = 0,
) -> str | None:
    """Return the person assigned to the usual pickup week containing a date.

    ``pickup_date`` is the actual, possibly holiday-shifted service date.
    Subtracting the verified shift recovers the usual pickup date, ensuring a
    cross-week holiday shift keeps the same assigned person. Weeks start on
    Monday (ISO weeks); weeks before the anchor rotate backwards modulo the
    roster length as well.
    """
    if not isinstance(pickup_date, date) or isinstance(pickup_date, datetime):
        raise TypeError("pickup_date must be a date")
    if not isinstance(anchor, date) or isinstance(anchor, datetime):
        raise TypeError("anchor must be a date")
    if isinstance(holiday_shift_days, bool) or not isinstance(holiday_shift_days, int):
        raise TypeError("holiday_shift_days must be an integer")
    if not names:
        return None

    usual_pickup = pickup_date - timedelta(days=holiday_shift_days)
    pickup_monday = usual_pickup - timedelta(days=usual_pickup.weekday())
    anchor_monday = anchor - timedelta(days=anchor.weekday())
    weeks_since_anchor = (pickup_monday - anchor_monday).days // 7
    return names[weeks_since_anchor % len(names)]
