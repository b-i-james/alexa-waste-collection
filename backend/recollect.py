"""Restricted ReCollect feed adapter.

The documented ReCollect URL shape comes from the pinned upstream
``doc/ics/recollect.md``. A calendar URL identifies a household and must not be
logged, returned to a client, or included in errors.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from backend.http_response import DeadlineHTTPSHandler, read_bounded_response


class RecollectError(RuntimeError):
    """A deliberately non-identifying feed error."""


_HOSTS = frozenset({"recollect.a.ssl.fastly.net", "recollect-us.global.ssl.fastly.net"})
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_PATH = re.compile(rf"/api/places/{_UUID}/services/[0-9]{{1,12}}/events\.en(?:-US)?\.ics")
_CLIENT_ID = re.compile(_UUID)
_MAX_BYTES = 1_000_000
_TIMEOUT_SECONDS = 5
_MAX_SUMMARY_CHARS = 512


def _material_parts(title: str) -> list[str]:
    """Split a bounded event title on commas and standalone ``and`` tokens."""
    parts = []
    start = 0
    index = 0
    length = len(title)
    while index < length:
        if title[index] == ",":
            parts.append(title[start:index].strip())
            index += 1
            start = index
            continue
        if title[index].isspace():
            token_start = index
            while index < length and title[index].isspace():
                index += 1
            if (title.startswith("and", index)
                    and (index + 3 == length or title[index + 3].isspace())):
                token_end = index + 3
                index = token_end
                while index < length and title[index].isspace():
                    index += 1
                part = title[start:token_start].strip()
                if part:
                    parts.append(part)
                start = index
                continue
            continue
        index += 1
    parts.append(title[start:].strip())
    # A comma may be followed by the conjunction, as in "trash, and recycling".
    return [part[4:].strip() if part.startswith("and ") else part for part in parts]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _canonical_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or not value.isascii():
        raise ValueError("invalid feed")
    # Reject controls and spaces before urlsplit can silently normalize them.
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        raise ValueError("invalid feed")
    parts = urlsplit(value)
    if (parts.scheme != "https" or parts.netloc not in _HOSTS or parts.fragment
            or not _PATH.fullmatch(parts.path)):
        raise ValueError("invalid feed")
    query = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
    if query and (len(query) != 1 or query[0][0] != "client_id"
                  or not _CLIENT_ID.fullmatch(query[0][1])):
        raise ValueError("invalid feed")
    # Upstream documents that client_id may be removed. Do not send it.
    return f"https://{parts.netloc}{parts.path}"


def fetch_feed(url: str) -> bytes:
    """Fetch a documented ReCollect feed without following redirects."""
    try:
        canonical = _canonical_url(url)
        request = Request(canonical, headers={"Accept": "text/calendar"})
        with build_opener(DeadlineHTTPSHandler(), _NoRedirect()).open(request, timeout=_TIMEOUT_SECONDS) as response:
            body = read_bounded_response(response, _MAX_BYTES, _TIMEOUT_SECONDS)
        if len(body) > _MAX_BYTES:
            raise ValueError("feed too large")
        return body
    except Exception:
        raise RecollectError("ReCollect feed is unavailable or invalid") from None


def get_collections(values: dict, timezone: str):
    """Parse supported all-day ReCollect events into a bounded schedule.

    Only all-day single events and simple weekly recurrences are supported.
    Exceptions and other recurrence forms fail closed rather than guessing.
    """
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo
    from icalendar import Calendar
    from backend.us_sources import _schedule

    try:
        if not isinstance(values, dict) or set(values) != {"url"}:
            raise ValueError("invalid feed")
        today = datetime.now(ZoneInfo(timezone)).date()
        end = today + timedelta(days=365)
        calendar = Calendar.from_ical(fetch_feed(values["url"]))
        if calendar.name != "VCALENDAR" or calendar.errors:
            raise ValueError("invalid calendar")
        by_date = {}
        names = {"trash": "garbage", "garbage": "garbage", "waste": "garbage",
                 "recycling": "recycling", "recycle": "recycling",
                 "organics": "food_yard", "compost": "food_yard", "composting": "food_yard",
                 "yard waste": "food_yard", "food and yard waste": "food_yard"}
        for event in calendar.walk("VEVENT"):
            if event.errors:
                raise ValueError("invalid event")
            if any(k in event for k in ("RECURRENCE-ID", "EXDATE", "EXRULE", "RDATE")):
                raise ValueError("unsupported recurrence")
            if event.get("STATUS", "").upper() == "CANCELLED":
                raise ValueError("unsupported cancellation")
            if ("DTSTART" not in event or "SUMMARY" not in event
                    or isinstance(event["DTSTART"], list) or isinstance(event["SUMMARY"], list)):
                raise ValueError("invalid event")
            day = event.decoded("DTSTART")
            if not isinstance(day, date) or isinstance(day, datetime):
                raise ValueError("unsupported date")
            raw_title = str(event["SUMMARY"]).strip()
            if len(raw_title) > _MAX_SUMMARY_CHARS:
                raise ValueError("summary too long")
            title = raw_title.lower()
            parts = [title] if title in names else [
                piece for piece in _material_parts(title)
            ]
            streams = {names[piece] for piece in parts if piece in names}
            if streams and any(piece not in names for piece in parts):
                raise ValueError("ambiguous materials")
            if not streams:
                continue
            rule = event.get("RRULE")
            if rule is None:
                if today <= day <= end:
                    by_date.setdefault(day, set()).update(streams)
                continue
            if isinstance(rule, list) or set(rule) - {"FREQ", "INTERVAL", "COUNT", "UNTIL"}:
                raise ValueError("unsupported recurrence")
            if rule.get("FREQ") != ["WEEKLY"]:
                raise ValueError("unsupported recurrence")
            def one_int(key, default):
                values = rule.get(key, [default])
                if len(values) != 1 or isinstance(values[0], bool):
                    raise ValueError("invalid recurrence")
                value = int(values[0])
                if value < 1 or value > 10000:
                    raise ValueError("invalid recurrence")
                return value
            interval = one_int("INTERVAL", 1)
            count = one_int("COUNT", 10000)
            until = rule.get("UNTIL", [end])
            if len(until) != 1 or not isinstance(until[0], date) or isinstance(until[0], datetime):
                raise ValueError("unsupported recurrence")
            if "COUNT" in rule and "UNTIL" in rule:
                raise ValueError("invalid recurrence")
            step = 7 * interval
            first = max(0, (today - day).days // step)
            for index in range(first, min(count, first + 54)):
                occurrence = day + timedelta(days=index * step)
                if occurrence > end or occurrence > until[0]:
                    break
                if occurrence >= today:
                    by_date.setdefault(occurrence, set()).update(streams)
        if not by_date:
            raise ValueError("no supported collections")
        return _schedule(by_date, "Organics")
    except Exception:
        raise RecollectError("ReCollect feed is unavailable or invalid") from None
