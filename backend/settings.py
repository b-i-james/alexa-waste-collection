"""Silent, full-screen APL settings and trusted Alexa account lookups."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

API = "https://api.amazonalexa.com"
TOKEN = "waste-settings"
DOCUMENT = json.loads(Path(__file__).with_name("settings.apl.json").read_text())


class DeviceAddressIssue(ValueError):
    """An Alexa device-address failure with a dedicated visual recovery step."""

    def __init__(self, issue):
        super().__init__(issue)
        self.issue = issue


def alexa_get(system, path):
    token = system.get("apiAccessToken")
    if not token:
        raise ValueError("Close and open Waste Collection again, or enter your street address here.")
    request = Request(API + path, headers={"Authorization": "Bearer " + token, "Accept-Language": "en-US"})
    with urlopen(request, timeout=3) as response:
        if response.status == 204:
            return {}
        return json.load(response)


def device_address(system):
    device = quote(system["device"]["deviceId"], safe="")
    try:
        address = alexa_get(system, f"/v1/devices/{device}/settings/address")
    except HTTPError as error:
        if error.code == 401:
            raise ValueError("Close and open Waste Collection again, or enter your street address here.") from None
        if error.code == 403:
            raise DeviceAddressIssue("permission") from None
        if error.code == 404:
            raise DeviceAddressIssue("missing") from None
        raise
    street = address.get("addressLine1")
    if not isinstance(street, str) or not street.strip():
        raise DeviceAddressIssue("missing")
    city = (address.get("city") or "").strip().casefold()
    if city != "seattle" or address.get("countryCode") != "US":
        raise DeviceAddressIssue("unsupported")
    return street.strip()


def verify_entitlement(system, product_id, now):
    """Return an expiry verified by Amazon or None when the item is not owned."""
    cursor = ""
    for _ in range(5):
        query = "?" + urlencode({"nextToken": cursor}) if cursor else ""
        result = alexa_get(system, "/v1/users/~current/skills/~current/inSkillProducts" + query)
        for item in result.get("inSkillProducts", []):
            if item.get("productId") != product_id:
                continue
            accepted_modes = {"LIVE"}
            if os.getenv("WASTE_ALLOW_TEST_ISP") == "true":
                accepted_modes.add("TEST")
            if (
                item.get("type") == "SUBSCRIPTION" and item.get("entitled") == "ENTITLED"
                and item.get("purchaseMode") in accepted_modes
            ):
                if not item.get("endTime"):
                    # Some Alexa entitlement responses omit the subscription period.
                    return (now + timedelta(minutes=10)).isoformat()
                expiry = datetime.fromisoformat(item["endTime"])
                return expiry.isoformat() if expiry > now else None
            return None
        cursor = result.get("nextToken", "")
        if not result.get("isTruncated"):
            return None
        if not cursor:
            break
    raise ValueError("Amazon did not return the complete subscription status.")


def render(data):
    return {"version": "1.0", "response": {"directives": [{
        "type": "Alexa.Presentation.APL.RenderDocument", "token": TOKEN,
        "document": DOCUMENT, "datasources": {"settings": data},
    }]}}
