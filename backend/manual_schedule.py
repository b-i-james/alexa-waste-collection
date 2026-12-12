"""Generate household-entered recurring pickup dates without location data."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
import re

from backend.seattle import Pickup


STREAMS = ("trash", "recycling", "food_yard")


@dataclass(frozen=True)
class ManualSchedule:
    pickups: tuple[Pickup, ...]


def _date(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("first_date must be YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("first_date must be a valid date") from None


def _today(value):
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValueError("today must be a date")


def normalize(values: dict, today: date) -> dict:
    """Validate the three independent streams and return serializable rules."""
    _today(today)
    if not isinstance(values, dict) or not values or set(values) - set(STREAMS):
        raise ValueError("Enter a first pickup date for at least one collection type.")
    result = {}
    for stream, rule in values.items():
        if not isinstance(rule, dict) or set(rule) - {"first_date", "interval_weeks"} or "first_date" not in rule:
            raise ValueError("invalid stream rule")
        first = _date(rule["first_date"])
        interval = rule.get("interval_weeks", 1)
        if not isinstance(interval, (int, Decimal)) or isinstance(interval, bool) or interval not in (1, 2):
            raise ValueError("interval_weeks must be 1 or 2")
        result[stream] = {"first_date": first.isoformat(), "interval_weeks": int(interval)}
    return result


def _six_months_after(day):
    month_index = day.year * 12 + day.month - 1 + 6
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def get_collections(rules: dict, today: date) -> ManualSchedule:
    """Return pickups from 30 days before today through six calendar months ahead.

    The caller supplies today in the household's time zone. Recurrences begin
    on first_date and never generate dates before it.
    """
    normalized = normalize(rules, today)
    start = today - timedelta(days=30)
    end = _six_months_after(today)
    by_date = {}
    for stream, rule in normalized.items():
        first = _date(rule["first_date"])
        step = rule["interval_weeks"] * 7
        offset = max(0, (start - first).days + step - 1) // step
        current = first + timedelta(days=offset * step)
        while current <= end:
            by_date.setdefault(current, set()).add(stream)
            if (end - current).days < step:
                break
            current += timedelta(days=step)
    return ManualSchedule(tuple(
        Pickup(date=day, garbage="trash" in streams, recycling="recycling" in streams,
               food_yard="food_yard" in streams)
        for day, streams in sorted(by_date.items())
    ))
