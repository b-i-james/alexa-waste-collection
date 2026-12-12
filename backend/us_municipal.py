"""Small, fail-closed adapters for municipal U.S. collection schedules."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo
from types import SimpleNamespace

from backend.seattle import Pickup
from backend.http_response import DeadlineHTTPSHandler, read_bounded_response


SAN_ANTONIO_URL = "https://gis.sanantonio.gov/swmd/mycollectionday/Request.aspx"
TALLAHASSEE_ADDRESS_URL = "https://handlersp.talgov.com/autosuggest/UtilSWAddressListUmax.ashx"
TALLAHASSEE_SCHEDULE_URL = "https://handlersp.talgov.com/solidwaste/UtilSWRedBlueUmax.ashx"
TIMEOUT_SECONDS = 5
MAX_RESPONSE_BYTES = 512_000
WEEKS_AHEAD = 26

_MODULES = {"sanantonio_gov", "talgov_com"}
_DAYS = {
    "MONDAY": 0, "TUESDAY": 1, "WEDNESDAY": 2, "THURSDAY": 3,
    "FRIDAY": 4, "SATURDAY": 5, "SUNDAY": 6,
}
_MATERIALS = {
    "garbage": "Garbage", "recycling": "Recycling", "food_yard": "Organics",
}


class MunicipalProviderError(RuntimeError):
    """A generic provider or response error that carries no private input."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_SAFE_OPENER = build_opener(DeadlineHTTPSHandler(), _NoRedirect())


def supported(module: str) -> bool:
    return module in _MODULES


def _json_get(url: str, params: dict, *, opener=None):
    query = urlencode(params)
    request = Request(f"{url}?{query}", headers={"Accept": "application/json"})
    try:
        open_request = opener or _SAFE_OPENER.open
        with open_request(request, timeout=TIMEOUT_SECONDS) as response:
            if getattr(response, "status", 200) != 200:
                raise ValueError("unexpected provider status")
            body = read_bounded_response(response, MAX_RESPONSE_BYTES, TIMEOUT_SECONDS)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("provider response too large")
        return json.loads(body)
    except Exception:
        raise MunicipalProviderError("Municipal collection service returned invalid data") from None


def _local_today(timezone: str | ZoneInfo) -> date:
    zone = ZoneInfo(timezone) if isinstance(timezone, str) else timezone
    if not isinstance(zone, ZoneInfo):
        raise ValueError("timezone must be a ZoneInfo or IANA name")
    return datetime.now(zone).date()


def _weekly(day_name: str, today: date) -> list[date]:
    weekday = _DAYS.get(day_name.upper().strip())
    if weekday is None:
        return []
    first = today + timedelta(days=(weekday - today.weekday()) % 7)
    return [first + timedelta(weeks=i) for i in range(WEEKS_AHEAD)]


def _merge_dates(dates: dict[date, set[str]]) -> tuple[Pickup, ...]:
    return tuple(
        Pickup(
            date=day,
            garbage="garbage" in kinds,
            recycling="recycling" in kinds,
            food_yard="food_yard" in kinds,
        )
        for day, kinds in sorted(dates.items())
    )


def _validated_address(address: object) -> str:
    if not isinstance(address, str):
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    address = address.strip()
    if not address or len(address) > 160:
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    return address


def _san_antonio(address: str, today: date, *, opener=None) -> tuple[Pickup, ...]:
    address = _validated_address(address)
    payload = _json_get(SAN_ANTONIO_URL, {"addr": address}, opener=opener)
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    attrs = payload[0].get("attributes")
    if not isinstance(attrs, dict):
        raise MunicipalProviderError("Municipal collection service returned invalid data")

    dates: dict[date, set[str]] = {}
    for field, kind in (("Garbage", "garbage"), ("Recycle", "recycling"), ("Organics", "food_yard")):
        day_name = attrs.get(field)
        if not isinstance(day_name, str) or day_name.upper() == "NO SERVICE":
            continue
        if field == "Organics" and attrs.get("isQualifyOrganics") not in (True, "true", "True", 1):
            continue
        for day in _weekly(day_name, today):
            dates.setdefault(day, set()).add(kind)
    # Brush and bulky are returned as provider-dated weeks; they do not map to
    # the three standard widget streams and are intentionally not relabeled.
    if not dates and not all(attrs.get(key) == "NO SERVICE" for key in ("Garbage", "Recycle", "Organics")):
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    return _merge_dates(dates)


def _tallahassee(address: str, today: date, *, opener=None) -> tuple[Pickup, ...]:
    address = _validated_address(address)
    suggestions = _json_get(TALLAHASSEE_ADDRESS_URL, {"address": address}, opener=opener)
    if not isinstance(suggestions, list):
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    normalized = " ".join(address.split()).casefold()
    matches = [
        item for item in suggestions
        if isinstance(item, dict) and isinstance(item.get("address"), str)
        and " ".join(item["address"].split()).casefold() == normalized
    ]
    if len(matches) != 1:
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    customer, service = matches[0].get("customernumber"), matches[0].get("serviceid")
    if not isinstance(customer, (str, int)) or not isinstance(service, (str, int)):
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    rows = _json_get(TALLAHASSEE_SCHEDULE_URL, {
        "customernumber": customer, "serviceid": service,
    }, opener=opener)
    if not isinstance(rows, list) or len(rows) > 100:
        raise MunicipalProviderError("Municipal collection service returned invalid data")

    dates: dict[date, set[str]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise MunicipalProviderError("Municipal collection service returned invalid data")
        for name in _DAYS:
            if row.get(f"pickup{name.lower()}") == "Yes":
                for day in _weekly(name, today):
                    dates.setdefault(day, set()).update(("garbage", "recycling"))
        # The upstream source exposes red/blue bulky dates by weekday/color.
        # It deliberately does not invent dates for those nonstandard streams.
    if not dates:
        raise MunicipalProviderError("Municipal collection service returned invalid data")
    return _merge_dates(dates)


def get_collections(module: str, values: dict, timezone: str | ZoneInfo, *, opener=None):
    """Return provider-derived pickups and display names for a supported module."""
    if not supported(module) or not isinstance(values, dict):
        raise ValueError("unsupported municipal provider")
    today = _local_today(timezone)
    address = values.get("address")
    try:
        if module == "sanantonio_gov":
            pickups = _san_antonio(address, today, opener=opener)
        else:
            pickups = _tallahassee(address, today, opener=opener)
        return SimpleNamespace(pickups=pickups, material_names=dict(_MATERIALS))
    except MunicipalProviderError:
        raise
    except Exception:
        raise MunicipalProviderError("Municipal collection service returned invalid data") from None
