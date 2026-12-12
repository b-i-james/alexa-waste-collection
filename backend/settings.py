"""Silent, full-screen APL settings and trusted Alexa account lookups."""

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from backend import setup_address

API = "https://api.amazonalexa.com"
TOKEN = "waste-settings"
REDEEM_CODE_COMMAND = "settings:redeem"
REDEEM_CODE_COMPONENT = "giftCodeField"
DOCUMENT = json.loads(Path(__file__).with_name("settings.apl.json").read_text())


class DeviceAddressIssue(ValueError):
    """An Alexa device-address failure with a dedicated visual recovery step."""

    def __init__(self, issue):
        super().__init__(issue)
        self.issue = issue


def alexa_get(system, path):
    token = system.get("apiAccessToken")
    if not token:
        raise ValueError("Close and reopen this screen, or enter your street address here.")
    request = Request(API + path, headers={"Authorization": "Bearer " + token, "Accept-Language": "en-US"})
    with urlopen(request, timeout=3) as response:
        if response.status == 204:
            return {}
        return json.load(response)


def device_address_data(system):
    device = quote(system["device"]["deviceId"], safe="")
    try:
        return alexa_get(system, f"/v1/devices/{device}/settings/address")
    except HTTPError as error:
        if error.code == 401:
            raise ValueError("Close and reopen this screen, or enter your street address here.") from None
        if error.code == 403:
            raise DeviceAddressIssue("permission") from None
        if error.code == 404:
            raise DeviceAddressIssue("missing") from None
        raise


def full_device_address(system):
    data = device_address_data(system)
    if not isinstance(data, dict) or not data.get("countryCode"):
        raise DeviceAddressIssue("missing")
    if data["countryCode"] != "US":
        raise DeviceAddressIssue("unsupported")
    try:
        return setup_address.alexa_address(data)
    except ValueError:
        raise DeviceAddressIssue("missing") from None


def device_address(system):
    address = device_address_data(system)
    street = address.get("addressLine1")
    if not isinstance(street, str) or not street.strip():
        raise DeviceAddressIssue("missing")
    city = (address.get("city") or "").strip().casefold()
    if city != "seattle" or address.get("countryCode") != "US":
        raise DeviceAddressIssue("unsupported")
    return street.strip()


@dataclass(frozen=True)
class Subscription:
    paid_until: str | None = None
    purchasable: bool = False
    mode_supported: bool = False


def verify_subscription(system, product_id, now):
    product = quote(product_id, safe="")
    item = alexa_get(system, f"/v1/users/~current/skills/~current/inSkillProducts/{product}")
    if item.get("productId") != product_id or item.get("type") != "SUBSCRIPTION":
        raise ValueError("Amazon returned an unexpected subscription product.")
    accepted_modes = {"LIVE"}
    if os.getenv("WASTE_ALLOW_TEST_ISP") == "true":
        accepted_modes.add("TEST")
    if item.get("purchaseMode") not in accepted_modes:
        return Subscription()
    if item.get("entitled") == "ENTITLED":
        raw_expiry = item.get("endTime")
        if not isinstance(raw_expiry, str):
            raise ValueError("Amazon did not return a subscription expiry.")
        expiry = datetime.fromisoformat(raw_expiry)
        if expiry.tzinfo is None:
            raise ValueError("Amazon did not return a valid subscription expiry.")
        if expiry > now:
            return Subscription(paid_until=expiry.isoformat(), mode_supported=True)
    elif item.get("entitled") != "NOT_ENTITLED":
        raise ValueError("Amazon did not return a valid subscription status.")
    return Subscription(purchasable=item.get("purchasable") == "PURCHASABLE", mode_supported=True)


def render(data):
    return {"version": "1.0", "response": {"directives": [{
        "type": "Alexa.Presentation.APL.RenderDocument", "token": TOKEN,
        "document": DOCUMENT, "datasources": {"settings": data},
    }]}}
