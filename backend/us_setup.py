"""Country-first setup driven by the pinned US provider catalog."""

from functools import lru_cache
import json
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


REGIONS = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}
COUNTRIES = {"US": "United States", "other": "Outside the United States"}
OUTSIDE_US = "Garbage Day is currently available only in the United States."
ZONES = {
    "eastern": "America/New_York", "central": "America/Chicago",
    "mountain": "America/Denver", "pacific": "America/Los_Angeles",
    "arizona": "America/Phoenix", "alaska": "America/Anchorage",
    "aleutian": "America/Adak", "hawaii": "Pacific/Honolulu",
}
TIMEZONE_FIELD = {
    "id": "_timezone", "label": "Your local time zone", "required": True,
    "hint": "Eastern, Central, Mountain, Pacific, Arizona, Alaska, Aleutian or Hawaii",
}
MANUAL_ID = "manual"
CALENDAR_LINK_ID = "recollect"
LOCAL_CALENDAR_TIMEZONES = {
    "city-of-apopka-fl": "America/New_York",
    "city-of-austin-tx": "America/Chicago",
    "city-of-bloomington": "America/Indiana/Indianapolis",
    "city-of-georgetown-tx": "America/Chicago",
    "city-of-houston-tx": "America/Chicago",
    "city-of-mckinney-tx": "America/Chicago",
    "city-of-orlando-fl": "America/New_York",
    "rogue-disposal-recycling-medford-or": "America/Los_Angeles",
    "university-park-tx": "America/Chicago",
}
MANUAL_PROVIDER = {
    "id": MANUAL_ID, "label": "Create a manual schedule", "module": "manual",
    "fields": [
        {"id": f"{key}{suffix}", "label": f"{name} {label}", "required": False, "hint": hint}
        for key, name in (("trash", "Trash"), ("recycling", "Recycling"), ("foodYard", "Food and yard waste"))
        for suffix, label, hint in (("Date", "first pickup", "YYYY-MM-DD"),
                                    ("Interval", "interval in weeks", "1 or 2; leave blank for weekly"))
    ],
}


@lru_cache(maxsize=1)
def catalog():
    data = json.loads(Path(__file__).with_name("us_catalog.json").read_text(encoding="utf-8"))
    return {provider["id"]: provider for provider in data["providers"]}


def providers_for(region):
    def sort_key(provider):
        return (not provider["regions"], provider["label"].casefold())

    return sorted((
        provider for provider in catalog().values()
        if not provider["regions"] or region in provider["regions"]
    ), key=sort_key)


def provider_by_id(provider_id):
    if not isinstance(provider_id, str):
        return None
    return MANUAL_PROVIDER if provider_id == MANUAL_ID else catalog().get(provider_id)


def fields(provider):
    if provider["module"] == "seattle_gov":
        return [{"id": "address", "label": "Seattle street address", "required": True,
                 "hint": "Street number and name"}]
    result = provider["fields"]
    return result if catalog_timezone(provider) else [*result, TIMEZONE_FIELD]


def catalog_timezone(provider):
    if provider["module"] == "sanantonio_gov":
        return "America/Chicago"
    if provider["module"] == "talgov_com":
        return "America/New_York"
    zone = LOCAL_CALENDAR_TIMEZONES.get(provider.get("id")) or provider.get("timezone")
    if not zone:
        return None
    try:
        return ZoneInfo(zone).key
    except (ZoneInfoNotFoundError, ValueError):
        return None


def source_key(provider):
    return provider["source_id"] if provider["module"] == "ics" else provider["module"]


def current_step(draft):
    if draft.get("country") != "US":
        return "country"
    if draft.get("provider"):
        return "details"
    if not draft.get("region"):
        return "address"
    return "provider"


def previous_step(draft):
    step = current_step(draft)
    if step == "details":
        if draft.get("providerInferred"):
            return {"country": "US"}
        return {key: value for key, value in draft.items() if key != "provider"}
    if step == "provider":
        return {"country": "US"}
    return {}


def view(draft, available):
    step = current_step(draft)
    result = {"setupStep": step}
    if step == "address":
        return result | {"setupUseDeviceAddress": True}
    if step == "details":
        provider = provider_by_id(draft["provider"])
        if provider and available(provider):
            result.update(setupProvider=provider["id"], setupProviderLabel=provider["label"],
                          setupFields=fields(provider),
                          setupManual=provider["id"] == MANUAL_ID,
                          setupUseDeviceAddress=provider["module"] == "seattle_gov" and "candidates" not in draft)
            key = source_key(provider)
            if key in {"nyc_gov", "sanantonio_gov", "talgov_com"}:
                result["setupProviderNote"] = "This provider supplies regular collection days. Check its holiday notices for exceptions."
            elif key == "ics_recollect":
                result["setupProviderNote"] = "Use the calendar link from your provider’s Add to calendar option."
            return result
        step = "provider"
        result["setupStep"] = step
    if step == "country":
        options = COUNTRIES.items()
    elif "candidates" in draft:
        local = [provider_by_id(key) for key in draft["candidates"]]
        options = [(provider["id"], provider["label"]) for provider in local if provider and available(provider)]
        if not options and available(provider_by_id(CALENDAR_LINK_ID)):
            options.append((CALENDAR_LINK_ID, "Use a collection calendar link"))
            result["setupProviderNote"] = "We couldn't match a local provider. You can use a calendar link or enter your schedule."
        options.append((MANUAL_ID, MANUAL_PROVIDER["label"]))
    else:
        options = [(MANUAL_ID, MANUAL_PROVIDER["label"]), *(
            (provider["id"], provider["label"] + ("" if available(provider) else " (coming later)"))
            for provider in providers_for(draft["region"])
        )]
    result["setupOptions"] = [{"id": key, "label": label} for key, label in options]
    return result


def select(draft, step, choice, available):
    if not isinstance(choice, str) or step != current_step(draft):
        raise ValueError("This setup screen changed. Try again.")
    if step == "country" and choice in COUNTRIES:
        if choice != "US":
            raise ValueError(OUTSIDE_US)
        return {"country": choice}
    if step == "provider":
        if choice == MANUAL_ID:
            return draft | {"provider": choice}
        if "candidates" in draft:
            options = view(draft, available)["setupOptions"]
            if any(option["id"] == choice for option in options):
                return draft | {"provider": choice}
            raise ValueError("Choose an option from this screen.")
        for provider in providers_for(draft["region"]):
            if provider["id"] == choice:
                if not available(provider):
                    raise ValueError("This provider is listed upstream and is still being verified for Garbage Day.")
                return draft | {"provider": choice}
    raise ValueError("Choose an option from this screen.")


def read_inputs(provider, components):
    if not isinstance(components, dict):
        components = {}
    result = {}
    for index, field in enumerate(fields(provider)):
        value = components.get(f"setupField{index}", "")
        if isinstance(value, dict):
            value = value.get("text", "")
        if not isinstance(value, str):
            value = ""
        value = value.strip()
        if len(value) > 250 or (not value and field["required"]):
            raise ValueError("Review the required fields before looking up your schedule.")
        if value:
            result[field["id"]] = value
    return result


def timezone(provider, values):
    if provider["module"] == "seattle_gov":
        return "America/Los_Angeles"
    default = catalog_timezone(provider)
    if default:
        return default
    try:
        return ZONES[values.pop("_timezone").casefold()]
    except KeyError:
        raise ValueError("Enter one of the time zones shown on this screen.") from None


def manual_rules(values):
    rules = {}
    for key, stream in (("trash", "trash"), ("recycling", "recycling"), ("foodYard", "food_yard")):
        day = values.get(f"{key}Date")
        interval = values.get(f"{key}Interval")
        if (interval and not day) or interval not in (None, "1", "2"):
            raise ValueError("Enter a first pickup date and choose an interval of 1 or 2 weeks.")
        if day:
            rules[stream] = {"first_date": day, "interval_weeks": int(interval or "1")}
    return rules
