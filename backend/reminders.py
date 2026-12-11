"""Pure pickup scheduling and widget-state rules.

The tier argument must come from trusted server-side configuration or account
entitlement. This module deliberately does not inspect client-provided claims.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re
import unicodedata
from typing import Literal
from zoneinfo import ZoneInfo


Tier = Literal["free", "paid"]


@dataclass(frozen=True)
class Pickup:
    """A provider-verified pickup date and optional verified holiday change."""

    actual_date: date
    recycling: bool = False
    holiday_shift_days: int | None = None
    holiday_name: str | None = None
    garbage: bool = True
    food_yard: bool = False

    @property
    def pickup_id(self) -> str:
        """Stable identifier for this pickup at one configured address."""
        return self.actual_date.isoformat()


@dataclass(frozen=True)
class TierPolicy:
    reminder_time: str
    days_before: tuple[int, ...]
    shared_completion: bool
    per_device_completion: bool


FREE_POLICY = TierPolicy(
    reminder_time="09:00",
    days_before=(1,),
    shared_completion=False,
    per_device_completion=True,
)
PAID_POLICY = TierPolicy(
    reminder_time="custom",
    days_before=(1, 2, 3),
    shared_completion=True,
    per_device_completion=False,
)


def get_policy(tier: Tier, *, self_hosted: bool = False) -> TierPolicy:
    """Return server-selected tier rules; self-hosted has full paid features."""
    if tier not in ("free", "paid"):
        raise ValueError("tier must be explicitly set to 'free' or 'paid'")
    if self_hosted:
        return PAID_POLICY
    return FREE_POLICY if tier == "free" else PAID_POLICY


def _zone(value: str | ZoneInfo) -> ZoneInfo:
    return value if isinstance(value, ZoneInfo) else ZoneInfo(value)


def _aware_local_datetime(day: date, local_time: time, zone: ZoneInfo) -> datetime:
    """Attach a zone and normalize a nonexistent DST wall time forward."""
    local = datetime.combine(day, local_time).replace(tzinfo=zone)
    round_trip = local.astimezone(timezone.utc).astimezone(zone)
    if round_trip.replace(tzinfo=None) != local.replace(tzinfo=None):
        return round_trip
    return local


def _parse_hhmm(value: str) -> time:
    if not isinstance(value, str) or re.fullmatch(r"\d{2}:\d{2}", value) is None:
        raise ValueError("custom_time must use local HH:MM format")
    try:
        return time.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("custom_time must be a valid local HH:MM time") from exc


def _schedule_time(
    tier: Tier,
    custom_time: str | None,
    *,
    self_hosted: bool,
) -> time:
    policy = get_policy(tier, self_hosted=self_hosted)
    if policy is FREE_POLICY:
        return time(9, 0)
    if custom_time is None:
        raise ValueError("paid and self-hosted schedules require custom_time")
    return _parse_hhmm(custom_time)


def pickup_expired(pickup: Pickup, now: datetime, timezone: str | ZoneInfo) -> bool:
    """Whether this pickup's widget window has ended at 09:00 on pickup day."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    zone = _zone(timezone)
    expiry = _aware_local_datetime(pickup.actual_date, time(9, 0), zone)
    return now.astimezone(zone) >= expiry


def reminder_due_at(
    pickup: Pickup,
    now: datetime,
    timezone: str | ZoneInfo,
    *,
    tier: Tier,
    custom_time: str | None = None,
    days_before: int = 1,
    self_hosted: bool = False,
) -> datetime | None:
    """Return the one local reminder time if it is still pending, else None.

    ``actual_date`` is provider-verified; offsets are calendar days in the
    configured local timezone. A reminder is never emitted at/after pickup-day
    09:00, nor retroactively after its scheduled local time.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    policy = get_policy(tier, self_hosted=self_hosted)
    if days_before not in policy.days_before:
        if policy is FREE_POLICY:
            # Paid-only choices do not alter the free schedule.
            days_before = 1
        else:
            raise ValueError("days_before must be 1, 2, or 3")
    zone = _zone(timezone)
    schedule_time = _schedule_time(tier, custom_time, self_hosted=self_hosted)
    scheduled_date = pickup.actual_date - timedelta(days=days_before)
    due = _aware_local_datetime(scheduled_date, schedule_time, zone)
    local_now = now.astimezone(zone)
    if local_now >= _aware_local_datetime(pickup.actual_date, time(9, 0), zone):
        return None
    if local_now > due:
        return None
    return due


def _holiday_text(pickup: Pickup) -> str | None:
    shift = pickup.holiday_shift_days
    if shift is None or shift == 0:
        return None
    amount = abs(shift)
    unit = "day" if amount == 1 else "days"
    direction = "early" if shift < 0 else "late"
    name = pickup.holiday_name or "the holiday"
    return f"Pickup is {amount} {unit} {direction} because of {name}"


def _idle_payload(pickup: Pickup | None = None) -> dict:
    if pickup is None:
        return {
            "status": "idle",
            "recycling": False,
            "garbage": False,
            "foodYard": False,
            "pickupId": None,
            "nextPickupText": None,
            "pickupDateText": None,
            "holidayText": None,
            "binStages": {},
            "pickupScopeText": None, "pickupActionText": None, "pickupDoneText": None,
        }
    day = pickup.actual_date
    date_text = f"{day:%A, %B} {day.day}"
    materials = _materials(pickup)
    waste = _material_phrase(materials, {})
    action = _action_phrase(materials, {})
    return {
        "status": "idle",
        "recycling": pickup.recycling,
        "garbage": pickup.garbage,
        "foodYard": pickup.food_yard,
        "pickupId": pickup.pickup_id,
        "nextPickupText": f"Next {waste} pickup is {date_text}",
        "pickupDateText": date_text,
        "pickupWeekdayText": day.strftime("%A"),
        "pickupMonthDayText": f"{day:%B} {day.day}",
        "holidayText": _holiday_text(pickup),
        "pickupScopeText": f"Next {waste} pickup",
        "pickupActionText": action,
        "pickupDoneText": f"Done taking out {waste}",
        "binStages": dict.fromkeys(materials, "closed"),
    }


_MATERIAL_DEFAULTS = {
    "trash": "trash",
    "recycling": "recycling",
    "foodYard": "food and yard waste",
}


def sanitize_material_names(material_names: object) -> dict[str, str]:
    """Keep short, plain display labels for canonical pickup streams."""
    if not isinstance(material_names, dict):
        return {}
    result = {}
    for key in _MATERIAL_DEFAULTS:
        value = material_names.get(key)
        if not isinstance(value, str):
            continue
        # Remove control/format characters, then retain ordinary readable
        # Unicode text and punctuation that commonly appears in stream names.
        value = re.sub(r"<[^>]*>", " ", value)
        value = "".join(
            " " if unicodedata.category(char)[0] == "C" else char
            for char in value
            if unicodedata.category(char)[0] == "C"
            or char.isalnum() or char.isspace() or char in "&'’-/"
        )
        value = " ".join(value.split())[:48].strip()
        if value:
            result[key] = value
    return result


def _materials(pickup: Pickup) -> tuple[str, ...]:
    return tuple(name for name, due in (("trash", pickup.garbage), ("recycling", pickup.recycling), ("foodYard", pickup.food_yard)) if due)


def _material_phrase(materials: tuple[str, ...], names: dict[str, str]) -> str:
    labels = _MATERIAL_DEFAULTS | names
    display = [labels[name] for name in materials]
    if len(display) <= 1:
        return display[0] if display else "waste"
    if len(display) == 2:
        return f"{display[0]} and {display[1]}"
    return f"{', '.join(display[:-1])}, and {display[-1]}"


def _action_phrase(materials: tuple[str, ...], names: dict[str, str]) -> str:
    phrases = {"trash": "the trash", "recycling": "recycling", "foodYard": "food and yard waste"}
    phrases.update(names)
    display = [phrases[name] for name in materials]
    if len(display) <= 1:
        return f"Take out {display[0]}" if display else "No bins due"
    joined = f"{', '.join(display[:-1])}, and {display[-1]}" if len(display) > 2 else f"{display[0]} and {display[1]}"
    return f"Take out {joined}"


def format_widget_state(
    pickup: Pickup | None,
    *,
    now: datetime,
    timezone: str | ZoneInfo,
    tier: Tier,
    custom_time: str | None = None,
    days_before: int = 1,
    self_hosted: bool = False,
    completed_pickup_id: str | None = None,
    previous_pickups: tuple[Pickup, ...] | list[Pickup] = (),
    material_names: object = None,
) -> dict:
    """Format widget state for the selected next pickup.

    The selected pickup stays in the idle payload before activation. It expires
    at 09:00 local on its actual date; callers can then select the next pickup.
    Completion applies only to the matching date ID and within the active
    interval [reminder time, pickup-day 09:00).
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if pickup is None:
        return _idle_payload()
    if pickup_expired(pickup, now, timezone):
        return _idle_payload()

    names = sanitize_material_names(material_names)
    payload = _idle_payload(pickup)
    if names:
        materials = _materials(pickup)
        payload["nextPickupText"] = f"Next {_material_phrase(materials, names)} pickup is {payload['pickupDateText']}"
        payload["pickupScopeText"] = f"Next {_material_phrase(materials, names)} pickup"
        payload["pickupActionText"] = _action_phrase(materials, names)
        payload["pickupDoneText"] = f"Done taking out {_material_phrase(materials, names)}"
        payload["binNameLabels"] = {name: names.get(name, _MATERIAL_DEFAULTS[name]) for name in materials}
    zone = _zone(timezone)
    policy = get_policy(tier, self_hosted=self_hosted)
    if policy is FREE_POLICY:
        offset = 1
        schedule_time = time(9, 0)
    else:
        if days_before not in policy.days_before:
            raise ValueError("days_before must be 1, 2, or 3")
        offset = days_before
        schedule_time = _schedule_time(tier, custom_time, self_hosted=self_hosted)
    activation = _aware_local_datetime(
        pickup.actual_date - timedelta(days=offset), schedule_time, zone
    )
    local_now = now.astimezone(zone)
    expiry = _aware_local_datetime(pickup.actual_date, time(9, 0), zone)
    days_until = (pickup.actual_date - local_now.date()).days
    if days_until == 0:
        payload["pickupRelativeText"] = "Today"
    elif days_until == 1:
        payload["pickupRelativeText"] = "Tomorrow"
    now_seconds = local_now.timestamp()
    activated = now_seconds >= activation.timestamp()
    if activated:
        payload["status"] = (
            "completed" if completed_pickup_id == pickup.pickup_id else "active"
        )
    stages = payload["binStages"]
    for name in stages:
        if activated:
            stages[name] = "open"
            continue
        previous = max(
            (item.actual_date for item in previous_pickups
             if item.actual_date < pickup.actual_date and name in _materials(item)),
            default=None,
        )
        if previous is not None:
            # Use elapsed seconds between pickup cutoffs across DST changes.
            start = _aware_local_datetime(previous, time(9), zone).timestamp()
            duration = expiry.timestamp() - start
            progress = (now_seconds - start) / duration
            if progress >= 0.9:
                stages[name] = "open"
            elif progress >= 0.5:
                stages[name] = "peeking"
    return payload
