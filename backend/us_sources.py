"""Reviewed US collection sources, adapted from the pinned upstream project.

Only providers explicitly listed here are executable. Catalog membership alone
is not evidence that a source's network behavior has been reviewed.
"""
from __future__ import annotations

import json
from importlib.util import find_spec
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from backend.seattle import Pickup
from backend import us_municipal
from backend.http_response import DeadlineHTTPSHandler, read_bounded_response


class SourceError(RuntimeError):
    """A deliberately non-identifying provider error."""


@dataclass(frozen=True)
class Schedule:
    pickups: tuple[Pickup, ...]
    material_names: dict[str, str]
    prem_code: None = None


# This endpoint is constant, and redirects are forbidden: no user supplied URL
# or address is ever interpreted as a destination.
_NYC_ENDPOINT = "https://dsnypublic.nyc.gov/dsny/api/geocoder/DSNYCollection"
TIMEOUT_SECONDS = 5
_WEEKDAYS = {name: i for i, name in enumerate((
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"
))}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def supported(provider: str) -> bool:
    return (
        provider in {"nyc_gov", "pgh_st"}
        or us_municipal.supported(provider)
        or (provider == "ics_recollect" and find_spec("icalendar") is not None)
    )


def _json_response(url: str):
    request = Request(url, headers={"Accept": "application/json"})
    with build_opener(DeadlineHTTPSHandler(), _NoRedirect()).open(request, timeout=TIMEOUT_SECONDS) as response:
        body = read_bounded_response(response, 1_000_000, TIMEOUT_SECONDS)
    if len(body) > 1_000_000:
        raise ValueError("response too large")
    data = json.loads(body)
    return data


def _nyc_response(address: str) -> dict:
    return _json_response(_NYC_ENDPOINT + "?" + urlencode({"address": address}))


def _pittsburgh(values: dict) -> Schedule:
    if set(values) != {"house_number", "street_name", "zipcode"}:
        raise ValueError("invalid parameters")
    number, street, zipcode = (values[key] for key in ("house_number", "street_name", "zipcode"))
    if type(number) is int and 0 <= number <= 99_999_999:
        number = str(number)
    if type(zipcode) is int and 10_000 <= zipcode <= 99_999:
        zipcode = str(zipcode)
    if any(not isinstance(value, str) or len(value) > 160 for value in (number, street, zipcode)):
        raise ValueError("invalid address")
    number, street, zipcode = number.strip(), street.strip(), zipcode.strip()
    if (not re.fullmatch(r"[0-9]{1,8}[A-Za-z]?", number)
            or not re.fullmatch(r"[A-Za-z0-9 \'-]{1,100}", street)
            or not re.fullmatch(r"[0-9]{5}", zipcode)):
        raise ValueError("invalid address")
    data = _json_response(f"https://pgh.st/locate/{number}/{quote(street, safe='')}/{zipcode}")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise ValueError("invalid response")
    by_date: dict[date, set[str]] = {}
    for field, stream in (("next_pickup_date", "garbage"), ("next_recycling_date", "recycling"), ("next_yard_date", "food_yard")):
        raw = data[0][field]
        if raw is None or raw == "":
            continue
        day = datetime.strptime(raw, "%m-%d-%Y").date()
        by_date.setdefault(day, set()).add(stream)
    return _schedule(by_date, "Yard waste")


def _schedule(by_date, organics_label):
    pickups = tuple(Pickup(date=day, garbage="garbage" in streams,
                           recycling="recycling" in streams,
                           food_yard="food_yard" in streams)
                    for day, streams in sorted(by_date.items()))
    return Schedule(pickups, {"trash": "Trash", "recycling": "Recycling", "foodYard": organics_label})


def get_collections(provider: str, values: dict, timezone: str) -> Schedule:
    """Return the next occurrence of each published NYC collection weekday.

    NYC supplies recurring weekdays, not a dated holiday calendar. Do not infer
    holiday shifts or fabricate dates beyond the next occurrence.
    """
    try:
        if not supported(provider) or not isinstance(values, dict):
            raise ValueError("unsupported source or parameters")
        if provider == "ics_recollect":
            from backend import recollect

            return recollect.get_collections(values, timezone)
        if us_municipal.supported(provider):
            return us_municipal.get_collections(provider, values, timezone)
        if provider == "pgh_st":
            ZoneInfo(timezone)
            return _pittsburgh(values)
        if set(values) != {"address"}:
            raise ValueError("invalid parameters")
        address = values["address"]
        if not isinstance(address, str) or len(address) > 300:
            raise ValueError("invalid address")
        address = address.strip()
        if not address:
            raise ValueError("invalid address")
        today = datetime.now(ZoneInfo(timezone)).date()
        data = _nyc_response(address)
        by_date: dict[date, set[str]] = {}
        for field, stream in (("RegularCollectionSchedule", "garbage"),
                              ("RecyclingCollectionSchedule", "recycling"),
                              ("OrganicsCollectionSchedule", "food_yard")):
            raw = data[field]
            if raw is None or raw == "":
                continue
            if not isinstance(raw, str):
                raise ValueError("invalid schedule")
            for item in raw.split(","):
                weekday = _WEEKDAYS[item.strip().lower()]
                day = today + timedelta(days=(weekday - today.weekday()) % 7)
                by_date.setdefault(day, set()).add(stream)
        return _schedule(by_date, "Composting")
    except Exception:
        # Provider exceptions may contain the address or full request URL.
        raise SourceError("Collection service is unavailable or returned invalid data") from None
