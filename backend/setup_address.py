"""Address normalization and privacy-preserving local provider matching."""
from __future__ import annotations

import re
import unicodedata

from backend import us_setup


_STATES = {name.casefold(): code for code, name in us_setup.REGIONS.items()}
_STATES.update({code.casefold(): code for code in us_setup.REGIONS})

# Explicitly named, supported municipal services. Matching requires both a city
# alias and its state; a state alone is never used to choose a provider.
_CITY_PROVIDERS = {
    ("new york", "NY"): {"new-york-city"},
    ("manhattan", "NY"): {"new-york-city"},
    ("brooklyn", "NY"): {"new-york-city"},
    ("bronx", "NY"): {"new-york-city"},
    ("the bronx", "NY"): {"new-york-city"},
    ("queens", "NY"): {"new-york-city"},
    ("staten island", "NY"): {"new-york-city"},
    ("pittsburgh", "PA"): {"city-of-pittsburgh"},
    ("san antonio", "TX"): {"city-of-san-antonio"},
    ("tallahassee", "FL"): {"city-of-tallahassee"},
    ("seattle", "WA"): {"seattle-public-utilities"},
}

# ReCollect offerings are named municipal/service-area calendars in the pinned
# catalog. They are safe to suggest only on an exact city and state match.
_RECOLLECT_CITIES = {
    ("apopka", "FL"): "city-of-apopka-fl",
    ("austin", "TX"): "city-of-austin-tx",
    ("bloomington", "IN"): "city-of-bloomington",
    ("cambridge", "MA"): "city-of-cambridge",
    ("chicago", "IL"): "city-of-chicago-il",
    ("denver", "CO"): "city-of-denver-co",
    ("flagstaff", "AZ"): "city-of-flagstaff-az",
    ("gastonia", "NC"): "city-of-gastonia-nc",
    ("georgetown", "TX"): "city-of-georgetown-tx",
    ("houston", "TX"): "city-of-houston-tx",
    ("lowell", "MA"): "city-of-lowell-ma",
    ("mckinney", "TX"): "city-of-mckinney-tx",
    ("orlando", "FL"): "city-of-orlando-fl",
    ("raleigh", "NC"): "city-of-raleigh-nc",
    ("roseville", "CA"): "city-of-roseville-ca",
    ("davenport", "IA"): "davenport-iowa-usa",
    ("san francisco", "CA"): "recology-san-francisco",
    ("medford", "OR"): "rogue-disposal-recycling-medford-or",
    ("sacramento", "CA"): "sacramento-county-ca",
    ("university park", "TX"): "university-park-tx",
}


def _text(value, limit=250):
    if isinstance(value, dict):
        value = value.get("text", "")
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    if len(value) > limit:
        raise ValueError("Please review the address and try again.")
    return value


def _component(components, key, alexa_key=None):
    value = components.get(alexa_key or key, "") if isinstance(components, dict) else ""
    return _text(value)


def _normalize(street, city, region, zipcode, country="US"):
    country = _text(country, 20).upper()
    if country and country not in {"US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"}:
        raise ValueError("Garbage Day is currently available only in the United States.")
    region = _text(region, 80)
    code = _STATES.get(region.casefold())
    if not code:
        raise ValueError("Please enter a valid U.S. state or territory.")
    zipcode = _text(zipcode, 16)
    match = re.fullmatch(r"([0-9]{5})(?:[- ]?([0-9]{4}))?", zipcode)
    if not match:
        raise ValueError("Please enter a five-digit ZIP code or ZIP+4.")
    zipcode = match.group(1) + ("-" + match.group(2) if match.group(2) else "")
    street = _text(street)
    city = _text(city)
    if not street or not city:
        raise ValueError("Please enter a street address, city, state, and ZIP code.")
    return {"street": street, "city": city, "region": code, "zip": zipcode}


def manual_address(components):
    """Read the four APL setup capture values and return normalized U.S. data."""
    if not isinstance(components, dict):
        raise ValueError("Please enter a complete U.S. address.")
    names = ("setupStreet", "setupCity", "setupState", "setupZip")
    return _normalize(*(_component(components, key) for key in names))


def alexa_address(address):
    """Normalize the Alexa Device Address API result; reject foreign addresses."""
    if not isinstance(address, dict) or not _text(address.get("countryCode", ""), 20):
        raise ValueError("Please enter a complete U.S. address.")
    return _normalize(_component(address, "street", "addressLine1"),
                       _component(address, "city"),
                       _component(address, "region", "stateOrRegion"),
                       _component(address, "zip", "postalCode"),
                       _component(address, "country", "countryCode"))


def _fold(text):
    value = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", value.casefold()).split())


def local_providers(address, available):
    """Return locally named providers matching exact normalized city + state."""
    if not isinstance(address, dict) or not callable(available):
        return []
    city = _fold(address.get("city", "")) if isinstance(address.get("city"), str) else ""
    region = _STATES.get(str(address.get("region", "")).casefold(), "")
    if not city or not region:
        return []
    key = (city, region)
    ids = set(_CITY_PROVIDERS.get(key, ()))
    recollect_id = _RECOLLECT_CITIES.get(key)
    if recollect_id:
        ids.add(recollect_id)
    # Keep ordering aligned with the catalog, without exposing or forwarding the
    # street/ZIP to the provider-selection path.
    return [p["id"] for p in us_setup.catalog().values()
            if p["id"] in ids and available(p)]


def provider_values(provider, address):
    """Derive provider fields that need no user input beyond a normalized address."""
    if not isinstance(provider, str):
        provider = provider.get("id", "") if isinstance(provider, dict) else ""
    if not isinstance(address, dict):
        raise ValueError("Please enter a complete U.S. address.")
    street = _text(address.get("street", ""))
    city = _text(address.get("city", ""))
    region = _STATES.get(str(address.get("region", "")).casefold(), "")
    zipcode = _text(address.get("zip", ""), 16)
    if not street or not city or not region:
        raise ValueError("Please enter a complete U.S. address.")
    if zipcode and not re.fullmatch(r"\d{5}(?:-\d{4})?", zipcode):
        raise ValueError("Please enter a valid ZIP code.")
    if provider in {"seattle-public-utilities", "city-of-san-antonio", "city-of-tallahassee"}:
        return {"address": street}
    if provider == "new-york-city":
        return {"address": ", ".join(x for x in (street, city, region, zipcode) if x)}
    if provider == "city-of-pittsburgh":
        match = re.fullmatch(r"\s*(\d{1,8}[A-Za-z]?)\s+(.+?)\s*", street)
        if not match:
            raise ValueError("For Pittsburgh, enter the house number first, followed by the street name.")
        return {"house_number": match.group(1), "street_name": match.group(2), "zipcode": zipcode[:5]}
    return {}
