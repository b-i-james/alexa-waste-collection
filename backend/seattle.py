"""Seattle Public Utilities' public solid-waste calendar adapter.

The provider flow is adapted from the MIT-licensed Seattle source listed in
THIRD_PARTY_NOTICES.md. No supplied address is retained in the returned data.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from urllib.error import URLError
from urllib.request import (
    HTTPHandler, HTTPRedirectHandler, Request, build_opener,
)
from backend.http_response import DeadlineHTTPSHandler, read_bounded_response


BASE_URL = "https://myutilities.seattle.gov/rest"
TIMEOUT_SECONDS = 5
MAX_RESPONSE_BYTES = 1_000_000
MAX_CALENDAR_ROWS = 1_000
CALENDAR_PAST_DAYS = 366
CALENDAR_FUTURE_DAYS = 366 * 3
MAX_PREM_CODE_LENGTH = 64
MAX_ADDRESS_LENGTH = 160


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _RejectHTTP(HTTPHandler):
    def http_open(self, req):
        raise URLError("Seattle provider requires HTTPS")


_HTTPS_OPENER = build_opener(_RejectHTTP(), DeadlineHTTPSHandler(), _RejectRedirects())
_PREM_CODE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def _valid_prem_code(value) -> bool:
    return isinstance(value, str) and len(value) <= MAX_PREM_CODE_LENGTH and bool(_PREM_CODE.fullmatch(value))


class SeattleProviderError(RuntimeError):
    """A deliberately generic error for provider failures or malformed data."""


@dataclass(frozen=True)
class Pickup:
    date: date
    garbage: bool
    recycling: bool
    holiday_shift_days: int | None = None
    holiday_name: str | None = None
    food_yard: bool = False


@dataclass(frozen=True)
class SeattleSchedule:
    prem_code: str
    pickups: tuple[Pickup, ...]


def _post_json(path: str, payload: dict, *, opener=None, form: bool = False, headers=None):
    body = urlencode(payload).encode() if form else json.dumps(payload).encode()
    request_headers = dict(headers or {})
    request_headers["Content-Type"] = (
        "application/x-www-form-urlencoded" if form else "application/json"
    )
    request = Request(f"{BASE_URL}/{path}", data=body, headers=request_headers)
    try:
        with (opener or _HTTPS_OPENER.open)(request, timeout=TIMEOUT_SECONDS) as response:
            body = read_bounded_response(response, MAX_RESPONSE_BYTES, TIMEOUT_SECONDS)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("provider response too large")
            return json.loads(body)
    except Exception:
        # Do not include provider responses, request data, or exception details.
        raise SeattleProviderError("Seattle collection service returned invalid data") from None


def _required(mapping, key):
    if not isinstance(mapping, dict) or key not in mapping:
        raise ValueError("missing provider field")
    return mapping[key]


def _resolve_prem_code(address: str, *, opener):
    result = _post_json("serviceorder/findaddress", {
        "address": {"addressLine1": address, "city": "", "zip": ""},
    }, opener=opener)
    matches = _required(result, "address")
    if not isinstance(matches, list) or not matches:
        raise ValueError("address not found")
    codes = {_required(match, "premCode") for match in matches}
    if len(codes) != 1:
        raise ValueError("ambiguous address")
    code, = codes
    if not _valid_prem_code(code):
        raise ValueError("invalid premises code")
    return code


def _holiday_dates(year: int):
    first_day = date(year, 11, 1)
    first_thursday = first_day + timedelta(days=(3 - first_day.weekday()) % 7)
    thanksgiving = first_thursday + timedelta(days=21)
    return (
        (thanksgiving, "Thanksgiving"),
        (date(year, 12, 25), "Christmas"),
        (date(year, 1, 1), "New Year’s Day"),
    )


def _confirmed_weekday(dates: set[date], supplied: int | None) -> int | None:
    """Return a confirmed regular weekday (Monday=0) or None if ambiguous."""
    if supplied is not None:
        if isinstance(supplied, bool) or not isinstance(supplied, int) or not 0 <= supplied <= 6:
            raise ValueError("regular_weekday must be Monday=0 through Sunday=6")
        return supplied
    counts = Counter(item.weekday() for item in dates)
    if not counts:
        return None
    ordered = counts.most_common()
    if len(ordered) > 1 and ordered[0][1] == ordered[1][1]:
        return None
    # Two calendar observations are the minimum evidence for a regular route.
    if ordered[0][1] < 2:
        return None
    return ordered[0][0]


def _holiday_for_pickup(collection_date: date, regular_weekday: int | None):
    if regular_weekday is None:
        return None, None
    for holiday_date, name in _holiday_dates(collection_date.year):
        if holiday_date.weekday() >= 5:
            continue
        if regular_weekday == holiday_date.weekday() and collection_date == holiday_date + timedelta(days=1):
            return 1, name
        # Seattle also moves the following day's route one day later when the
        # holiday closes a weekday, e.g. Friday service moves to Saturday.
        if (regular_weekday == (holiday_date.weekday() + 1) % 7
                and regular_weekday < 5
                and collection_date == holiday_date + timedelta(days=2)):
            return 1, name
    return None, None


def get_collections(
    address: str | None = None,
    *,
    prem_code: str | None = None,
    regular_weekday: int | None = None,
    opener=None,
) -> SeattleSchedule:
    """Fetch actual garbage, recycling, and food/yard dates for one premise.

    ``regular_weekday`` uses Python's weekday convention: Monday=0. If omitted,
    the adapter infers a weekday only when the provider calendar has at least
    two observations on a unique modal weekday. Seattle's calendar does not
    explicitly mark a collection as holiday-delayed; holiday metadata is
    therefore added only when that usual weekday and the actual date match the
    documented one-day rule. Provider calendars do not include weather delays.
    """
    try:
        if prem_code is None:
            if (not isinstance(address, str) or len(address) > MAX_ADDRESS_LENGTH
                    or not address.strip()):
                raise ValueError("address required")
            resolved = _resolve_prem_code(address.strip(), opener=opener)
        else:
            if not isinstance(prem_code, str) or not _valid_prem_code(prem_code.strip()):
                raise ValueError("invalid premises code")
            resolved = prem_code.strip()

        account_info = _post_json("serviceorder/findAccount", {
            "address": {"premCode": resolved},
        }, opener=opener)
        account_number = _required(_required(account_info, "account"), "accountNumber")
        token_info = _post_json("auth/guest", {
            "grant_type": "password", "username": "guest", "password": "guest",
        }, opener=opener, form=True)
        token = _required(token_info, "access_token")
        if not isinstance(token, str) or not token:
            raise ValueError("invalid token")
        headers = {"Authorization": f"Bearer {token}"}
        summary = _post_json("guest/swsummary", {
            "customerId": "guest",
            "accountContext": {
                "accountNumber": account_number, "personId": None,
                "companyCd": None, "serviceAddress": None,
            },
        }, opener=opener, headers=headers)
        services = _required(_required(_required(summary, "accountSummaryType"), "swServices")[0], "services")
        context = _required(summary, "accountContext")
        service_points = {}
        for service in services:
            name = _required(service, "description")
            point = _required(service, "servicePointId")
            if name in ("Garbage", "Recycle", "Food/Yard Waste"):
                service_points[point] = name
        garbage_points = {point for point, name in service_points.items() if name == "Garbage"}
        if not garbage_points:
            raise ValueError("garbage service missing")
        calendar = _post_json("solidwastecalendar", {
            "customerId": "guest",
            "accountContext": {
                "accountNumber": account_number,
                "personId": _required(context, "personId"),
                "companyCd": _required(context, "companyCd"),
            },
            "servicePoints": list(service_points),
        }, opener=opener, headers=headers)
        calendar = _required(calendar, "calendar")
        garbage_dates = set()
        recycling_dates = set()
        food_yard_dates = set()
        for point, name in service_points.items():
            raw_dates = _required(calendar, point)
            if not isinstance(raw_dates, list) or len(raw_dates) > MAX_CALENDAR_ROWS:
                raise ValueError("invalid date list")
            parsed = {datetime.strptime(item, "%m/%d/%Y").date() for item in raw_dates}
            today = date.today()
            if any(
                item < today - timedelta(days=CALENDAR_PAST_DAYS)
                or item > today + timedelta(days=CALENDAR_FUTURE_DAYS)
                for item in parsed
            ):
                raise ValueError("calendar date outside supported horizon")
            if name == "Garbage":
                garbage_dates.update(parsed)
            elif name == "Recycle":
                recycling_dates.update(parsed)
            else:
                food_yard_dates.update(parsed)
        garbage_weekday = _confirmed_weekday(garbage_dates, regular_weekday)
        recycling_weekday = _confirmed_weekday(recycling_dates, None)
        food_yard_weekday = _confirmed_weekday(food_yard_dates, None)
        all_dates = garbage_dates | recycling_dates | food_yard_dates
        pickups_list = []
        for collection_date in sorted(all_dates):
            garbage = collection_date in garbage_dates
            recycling = collection_date in recycling_dates
            food_yard = collection_date in food_yard_dates
            if garbage:
                route_weekday = garbage_weekday
            else:
                route_weekdays = []
                if recycling:
                    route_weekdays.append(recycling_weekday)
                if food_yard:
                    route_weekdays.append(food_yard_weekday)
                # Mixed non-garbage streams may have different routes. Only
                # claim a holiday when every contributing route is confirmed
                # and agrees on its usual weekday.
                if route_weekdays and all(day is not None for day in route_weekdays) and len(set(route_weekdays)) == 1:
                    route_weekday = route_weekdays[0]
                else:
                    route_weekday = None
            shift_days, holiday_name = _holiday_for_pickup(collection_date, route_weekday)
            pickups_list.append(Pickup(
                date=collection_date,
                garbage=garbage,
                recycling=recycling,
                holiday_shift_days=shift_days,
                holiday_name=holiday_name,
                food_yard=food_yard,
            ))
        pickups = tuple(
            pickups_list
        )
        return SeattleSchedule(prem_code=resolved, pickups=pickups)
    except SeattleProviderError:
        raise
    except Exception:
        raise SeattleProviderError("Seattle collection service returned invalid data") from None
