"""Alexa Lambda endpoint and scheduled widget refresh."""

from datetime import datetime, timezone
import json
import logging
import os
from time import perf_counter
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from backend import commerce, settings, setup_address, us_setup, widget_test
from backend.provider_privacy import ProviderConfigCipher, ProviderConfigError
from backend.service import WasteService
from backend.store import DynamoStore

NAMESPACE = "WastePickup"
LEGACY_NAMESPACE = "WasteReminder"
KEY = "state"
COMPLETE_EVENT = "waste-reminder:complete"
SETTINGS_EVENT = "waste-reminder:settings"
TICK_EVENT = "refresh-waste-reminders"
CALENDAR_EVENT = "refresh-waste-calendars"
USER_EVENT = "Alexa.Presentation.APL.UserEvent"
INSTALLED = "Alexa.DataStore.PackageManager.UsagesInstalled"
REMOVED = "Alexa.DataStore.PackageManager.UsagesRemoved"
SKILL_ENABLED = "AlexaSkillEvent.SkillEnabled"
SKILL_DISABLED = "AlexaSkillEvent.SkillDisabled"
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def post_json(request):
    with urlopen(request, timeout=3) as response:
        return json.load(response)


def datastore_update(target, content, *, namespace=NAMESPACE):
    auth = post_json(Request(
        "https://api.amazon.com/auth/o2/token",
        data=urlencode({
            "grant_type": "client_credentials",
            "client_id": os.environ["ALEXA_CLIENT_ID"],
            "client_secret": os.environ["ALEXA_CLIENT_SECRET"],
            "scope": "alexa::datastore",
        }).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    ))
    result = post_json(Request(
        "https://api.amazonalexa.com/v1/datastore/commands",
        data=json.dumps({
            "target": target,
            "commands": [{
                "type": "PUT_OBJECT",
                "namespace": namespace,
                "key": KEY,
                "content": content,
            }],
        }).encode(),
        headers={
            "Authorization": "Bearer " + auth["access_token"],
            "Content-Type": "application/json",
        },
    ))
    return result["results"]


def complete(user_id):
    """Compatibility for the original development-only synthetic widget."""
    deliveries = datastore_update(
        {"type": "USER", "id": user_id}, {"status": "completed"}, namespace=LEGACY_NAMESPACE,
    )
    successes = sum(item["type"] == "SUCCESS" for item in deliveries)
    LOGGER.info("Widget completion delivered to %s/%s targets", successes, len(deliveries))


def send_devices(device_ids, content):
    deliveries = datastore_update({"type": "DEVICES", "items": device_ids}, content)
    targets = set(device_ids)
    successes = {row["deviceId"] for row in deliveries if row.get("type") == "SUCCESS"} & targets
    LOGGER.info("Widget %s delivered to %s/%s registered devices", content["status"], len(successes), len(device_ids))
    return successes


def service():
    import boto3

    table = boto3.resource("dynamodb").Table(os.environ["WASTE_TABLE_NAME"])
    provider_key = os.getenv("WASTE_PROVIDER_CONFIG_KEY_ARN")
    return WasteService(
        DynamoStore(table), send_devices,
        self_hosted=os.getenv("WASTE_SELF_HOSTED") == "true",
        widget_tests=os.getenv("WASTE_WIDGET_TEST_ENABLED") == "true",
        gift_codes_enabled=os.getenv("WASTE_GIFT_CODES_ENABLED") == "true",
        gift_code_key=os.getenv("WASTE_GIFT_CODE_KEY", ""),
        provider_cipher=ProviderConfigCipher(boto3.client("kms"), provider_key) if provider_key else None,
    )


def silent(request_type):
    response = {}
    if request_type in {USER_EVENT, "LaunchRequest", "IntentRequest"}:
        response["shouldEndSession"] = True
    return {"version": "1.0", "response": response}


def speak(text):
    return {"version": "1.0", "response": {
        "outputSpeech": {"type": "PlainText", "text": text}, "shouldEndSession": True,
    }}


def refresh_entitlement(app, system, user_id, now):
    product = os.getenv("WASTE_PRODUCT_ID")
    if product and not app.self_hosted and system.get("apiAccessToken"):
        try:
            offer = settings.verify_subscription(system, product, now)
            app.set_entitlement(user_id, offer.paid_until, purchasable=offer.purchasable)
            return offer
        except (OSError, ValueError, KeyError):
            LOGGER.warning("Could not refresh Alexa subscription status.")
    return None


def complimentary_access_active(app, user_id, now):
    """A gift unlock grants Plus access without authorizing an Amazon purchase."""
    store = getattr(app, "store", None)
    if store is None:
        return False
    try:
        until = store.get(user_id).get("complimentaryUntil")
    except Exception:
        LOGGER.warning("Could not verify complimentary access before a purchase request.")
        return True
    if not isinstance(until, str):
        return False
    try:
        expiry = datetime.fromisoformat(until.replace("Z", "+00:00"))
    except ValueError:
        return True
    return expiry.tzinfo is None or expiry > now


def settings_event(app, request, system, user_id, device_id, now, *, notice=""):
    address_issue = ""
    alert_only = False
    product = os.getenv("WASTE_PRODUCT_ID")
    commerce_enabled = bool(product and system.get("apiAccessToken")) and not app.self_hosted
    display = "Alexa.Presentation.APL" in system.get("device", {}).get("supportedInterfaces", {})
    if request["type"] in {"LaunchRequest", "IntentRequest"}:
        intent = request.get("intent", {})
        name = intent.get("name")
        if name in {"AMAZON.CancelIntent", "AMAZON.StopIntent"}:
            return silent(request["type"])
        if name == "AMAZON.HelpIntent":
            message = "Open Garbage Day on an Echo Show and tap the gear to set up your collection schedule and reminders."
            if commerce_enabled:
                message += " You can also ask to buy or cancel Garbage Day Plus."
            return speak(message)
        if name in {"BuySubscriptionIntent", "CancelSubscriptionIntent", "RefundSubscriptionIntent"}:
            buying = name == "BuySubscriptionIntent"
            gift_active = complimentary_access_active(app, user_id, now) if buying else False
            offer = refresh_entitlement(app, system, user_id, now) if commerce_enabled else None
            if offer and ((buying and offer.purchasable and not gift_active) or (not buying and offer.paid_until)):
                return {"version": "1.0", "response": {
                    "directives": [commerce.directive("Buy" if buying else "Cancel", product)],
                    "shouldEndSession": True,
                }}
            return speak("Subscription options are unavailable right now. Please try again later.")
        alert_only = intent.get("name") == "ShowReminderIntent"
        if intent.get("name") == "SetupCollectionIntent":
            country = intent.get("slots", {}).get("country", {}).get("value")
            if country and "".join(char for char in country.casefold() if char.isalpha()) not in {
                "us", "usa", "unitedstates", "unitedstatesofamerica", "america",
            }:
                return {"version": "1.0", "response": {
                    "outputSpeech": {"type": "PlainText", "text": us_setup.OUTSIDE_US},
                    "shouldEndSession": True,
                }}
            if "Alexa.Presentation.APL" in system.get("device", {}).get("supportedInterfaces", {}):
                app.edit_setup(user_id, device_id, start=True)
                if country:
                    app.edit_setup(user_id, device_id, step="country", choice="US")
        refresh_entitlement(app, system, user_id, now)
        if not display:
            if alert_only:
                return silent(request["type"])
            return speak("Open Garbage Day on an Echo Show to set up your collection schedule and reminders.")
    elif request["type"] == "Connections.Response":
        if not commerce_enabled or not commerce.valid_response(request, product):
            notice = "The subscription request could not be completed. Open Garbage Day settings on an Echo Show to continue."
            if not display:
                return speak(notice)
            data = app.settings(user_id, device_id, now, notice)
            result = settings.render(data | {
                "alertOnly": False, "addressIssue": "",
                "giftCodesEnabled": getattr(app, "gift_codes_enabled", False) is True,
                "purchaseAvailable": False, "subscriptionManageable": False,
            })
            result["response"]["outputSpeech"] = {"type": "PlainText", "text": notice}
            return result
        offer = refresh_entitlement(app, system, user_id, now)
        if offer is not None:
            try:
                app.publish(user_id, now)
            except Exception:
                LOGGER.warning("Could not publish the verified subscription update immediately.")
        if offer and offer.paid_until and request.get("name") == "Buy":
            notice = "Done sync is on across your Echo Shows."
        else:
            notice = commerce.response_outcome(request, product)
        if not display:
            return speak(notice + " Open Garbage Day on an Echo Show to continue.")
    elif request.get("token") == settings.TOKEN:
        args = request.get("arguments", [])
        if not args:
            return silent(request["type"])
        command, *values = args
        try:
            if command in {"settings:buy", "settings:manage"} and not values:
                offer = refresh_entitlement(app, system, user_id, now) if commerce_enabled else None
                buying = command == "settings:buy"
                gift_active = complimentary_access_active(app, user_id, now) if buying else False
                if offer and ((buying and offer.purchasable and not gift_active) or (not buying and offer.paid_until)):
                    return {"version": "1.0", "response": {
                        "directives": [commerce.directive("Buy" if buying else "Cancel", product)],
                        "shouldEndSession": True,
                    }}
                notice = "Subscription options are unavailable right now."
            elif command == "settings:manual" and len(values) == 1:
                app.save_address(user_id, values[0], now)
                notice = "Collection address saved."
            elif command == "settings:device" and not values:
                app.save_address(user_id, settings.device_address(system), now)
                notice = "Alexa device address saved."
            elif command == "settings:setup-start" and not values:
                app.edit_setup(user_id, device_id, start=True)
            elif command == "settings:setup-back" and not values:
                app.edit_setup(user_id, device_id, back=True)
            elif command == "settings:setup-cancel" and not values:
                app.edit_setup(user_id, device_id, cancel=True)
            elif command == "settings:setup-select" and len(values) == 2:
                app.edit_setup(user_id, device_id, step=values[0], choice=values[1])
            elif command == "settings:setup-skip-address" and not values:
                app.edit_setup(user_id, device_id, skip_address=True)
            elif command in {"settings:setup-address", "settings:setup-address-device"} and not values:
                if command == "settings:setup-address-device":
                    address = settings.full_device_address(system)
                else:
                    address = setup_address.manual_address(request.get("components"))
                if app.accept_setup_address(user_id, device_id, address, now):
                    notice = "Collection schedule saved."
                    app.publish(user_id, now)
            elif command == "settings:setup-device" and len(values) == 1:
                app.save_setup(user_id, device_id, values[0], {}, now, alexa_address=settings.device_address(system))
                notice = "Alexa device address saved."
                app.publish(user_id, now)
            elif command == "settings:setup-save" and len(values) == 1:
                app.save_setup(user_id, device_id, values[0], request.get("components"), now)
                manual = values[0] == us_setup.MANUAL_ID
                notice = "Manual schedule saved." if manual else "Collection service saved."
                app.publish(user_id, now, completion_device=device_id if manual else None)
            elif command == "settings:preferences" and len(values) == 3:
                refresh_entitlement(app, system, user_id, now)
                app.save_preferences(user_id, *values, now)
                notice = "Reminder settings saved."
            elif command == settings.REDEEM_CODE_COMMAND and not values:
                components = request.get("components")
                code = components.get(settings.REDEEM_CODE_COMPONENT) if isinstance(components, dict) else None
                if not getattr(app, "gift_codes_enabled", False) or not display:
                    notice = "Code redemption is unavailable."
                elif not isinstance(code, str) or not code.strip():
                    notice = "Enter a code to redeem it."
                else:
                    try:
                        app.redeem_code(user_id, code, now)
                    except (ValueError, RuntimeError):
                        notice = "That code could not be redeemed. Check the code and try again."
                    else:
                        notice = "Garbage Day Plus is unlocked for one year. No subscription was started."
            elif command == "settings:clear" and not values:
                app.clear_settings(user_id, device_id, now)
                notice = "Address, schedule and chore names cleared."
            elif command == "settings:erase-all" and not values:
                try:
                    cleanup_pending = app.erase_household(user_id)
                except RuntimeError:
                    notice = "Deletion could not finish. Please try again."
                else:
                    if cleanup_pending is not None:
                        notice = "Saved Garbage Day data was deleted."
                        if cleanup_pending:
                            notice += " Display cleanup is pending. Remove any old Garbage Day widgets that remain."
                        return settings.render({
                            "dataErased": True,
                            "notice": notice + " Disable and re-enable the skill to start again.",
                        })
                    notice = "This deletion request expired. Open Garbage Day to try again."
            elif command == "settings:done" and len(values) == 2:
                app.complete_and_publish(user_id, device_id, values[0], now)
                alert_only = values[1] is True
        except settings.DeviceAddressIssue as error:
            address_issue = error.issue
        except ValueError as error:
            notice = str(error)
        except (OSError, RuntimeError, ProviderConfigError):
            notice = "The collection schedule could not be loaded. Try again."
    else:
        return silent(request["type"])
    data = app.settings(user_id, device_id, now, notice)
    if alert_only and data["status"] != "active":
        return silent(request["type"])
    result = settings.render(data | {
        "alertOnly": alert_only, "addressIssue": address_issue,
        "giftCodesEnabled": getattr(app, "gift_codes_enabled", False) is True,
        "purchaseAvailable": bool(commerce_enabled and data.get("purchaseAvailable")),
        "subscriptionManageable": bool(commerce_enabled and data.get("amazonSubscriber")),
    })
    if request["type"] == "Connections.Response":
        result["response"]["outputSpeech"] = {"type": "PlainText", "text": notice}
    return result


def operator_handler(event, _context):
    if not isinstance(event, dict) or event.get("action") != "widget-test":
        return {"status": "invalid"}
    verb = event.get("command")
    keys = {"action", "command"}
    expected_target_hash = None
    if verb in ("pair", "pair-install"):
        keys.add("expectedTargetHash")
        expected_target_hash = event.get("expectedTargetHash")
        if not widget_test.valid_target_hash(expected_target_hash):
            return {"status": "invalid"}
    elif verb not in ("status", "fire", "cancel"):
        return {"status": "invalid"}
    if event.keys() != keys:
        return {"status": "invalid"}
    if not os.getenv("WASTE_TABLE_NAME") or os.getenv("WASTE_WIDGET_TEST_ENABLED") != "true":
        return {"status": "disabled"}
    return widget_test.command(service(), verb, datetime.now(timezone.utc), expected_target_hash)


def scheduler_handler(event, context):
    if event == {"action": TICK_EVENT}:
        phase = "delivery"
    elif event == {"action": CALENDAR_EVENT}:
        phase = "provider"
    else:
        raise PermissionError("Unexpected scheduler event")
    if not os.getenv("WASTE_TABLE_NAME"):
        raise RuntimeError("Scheduler requires a state table")
    remaining = context.get_remaining_time_in_millis if context is not None else None
    service().tick(datetime.now(timezone.utc), phase, remaining)
    return {"status": "completed"}


def lambda_handler(event, _context):
    # This entry point is exclusively for the Alexa Skills Kit trigger.
    if not isinstance(event, dict) or "action" in event:
        raise PermissionError("Unexpected Alexa event")
    has_store = bool(os.getenv("WASTE_TABLE_NAME"))
    system = event.get("context", {}).get("System", {})
    if system.get("application", {}).get("applicationId") != os.environ["ALEXA_SKILL_ID"]:
        raise PermissionError("Unexpected Alexa skill")

    request = event["request"]
    request_type = request["type"]
    args = request.get("arguments", [])
    if not has_store:
        if request_type == USER_EVENT and args == [COMPLETE_EVENT]:
            complete(system["user"]["userId"])
        return silent(request_type)

    user_id = system.get("user", {}).get("userId")
    if not isinstance(user_id, str) or not user_id:
        return silent(request_type)

    app = service()
    now = datetime.now(timezone.utc)
    if request_type in {SKILL_ENABLED, SKILL_DISABLED}:
        timestamp = request.get("eventCreationTime") or request.get("timestamp")
        body = request.get("body") or {}
        try:
            published = request.get("eventPublishingTime")
            if published and abs((now - app.lifecycle_time(published)).total_seconds()) > 150:
                return silent(request_type)
            if request_type == SKILL_ENABLED:
                app.skill_enabled(user_id, timestamp)
            elif isinstance(body, dict):
                app.skill_disabled(user_id, body.get("userInformationPersistenceStatus"), timestamp)
        except ValueError:
            LOGGER.warning("Ignored an invalid Alexa skill lifecycle event.")
        return silent(request_type)

    device_id = system.get("device", {}).get("deviceId")
    if not device_id:
        return silent(request_type)
    if not app.authorize_request(user_id, request.get("timestamp")):
        if request_type == "LaunchRequest" or (request_type == USER_EVENT and args == [SETTINGS_EVENT]):
            if "Alexa.Presentation.APL" in system.get("device", {}).get("supportedInterfaces", {}):
                return settings.render({
                    "dataErased": True,
                    "notice": "To start Garbage Day again, disable and re-enable the skill in the Alexa app.",
                })
        return silent(request_type)
    if request_type in {INSTALLED, REMOVED}:
        app.register(user_id, device_id, request_type == INSTALLED)
        if request_type == INSTALLED:
            widget_test.pair_device(app, user_id, device_id, now, source="install")
            app.publish(user_id, now, only_device=device_id)
        return silent(request_type)
    if (request_type == "IntentRequest"
            and request.get("intent", {}).get("name") == "PickupRoutineIntent"):
        speech = app.pickup_routine(user_id, device_id, now)
        if speech is None:
            return silent(request_type)
        return {"version": "1.0", "response": {
            "outputSpeech": {"type": "PlainText", "text": speech},
            "shouldEndSession": True,
        }}
    if request_type == USER_EVENT and args[:1] == [COMPLETE_EVENT]:
        started = perf_counter()
        response = silent(request_type)
        if len(args) != 2 or not isinstance(args[1], str) or not args[1]:
            LOGGER.info("Ignored widget completion without a pickup ID.")
            return response
        refresh_entitlement(app, system, user_id, now)
        if app.complete_and_publish(user_id, device_id, args[1], now):
            LOGGER.info("Widget acknowledgement handled in %.0f ms", (perf_counter() - started) * 1000)
            if request.get("presentationUri"):
                response["response"]["directives"] = [{
                    "type": "Alexa.Presentation.APL.ExecuteCommands",
                    "presentationUri": request["presentationUri"],
                    "commands": [
                        {"type": "SetValue", "componentId": "wasteReminder",
                         "property": "completedPickupId", "value": args[1]},
                    ],
                }]
        return response
    if request_type == USER_EVENT and args == [SETTINGS_EVENT]:
        # Reuse LaunchRequest's silent settings path, including its capability
        # and entitlement checks. This event only opens the screen; it does not
        # read the device address or change settings.
        if "Alexa.Presentation.APL" not in system.get("device", {}).get("supportedInterfaces", {}):
            refresh_entitlement(app, system, user_id, now)
            return silent(request_type)
        paired = widget_test.pair_from_settings(app, user_id, device_id, now)
        notice = "This Show is paired for test reminders." if paired else ""
        return settings_event(app, {"type": "LaunchRequest"}, system, user_id, device_id, now, notice=notice)
    if request_type in {"LaunchRequest", "IntentRequest", USER_EVENT, "Connections.Response"}:
        return settings_event(app, request, system, user_id, device_id, now)
    return silent(request_type)
