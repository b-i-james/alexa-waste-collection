from datetime import datetime, timezone
import os
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from backend import handler, settings


class AlexaSetupTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, tzinfo=timezone.utc)
        self.system = {"device": {"deviceId": "fixture", "supportedInterfaces": {"Alexa.Presentation.APL": {}}}}

    def test_setup_by_voice_explains_us_only_and_accepts_us(self):
        app = Mock()
        app.settings.return_value = {"status": "idle", "setupStep": "region"}
        slot = {"value": "Canada"}
        request = {"type": "IntentRequest", "intent": {
            "name": "SetupCollectionIntent", "slots": {"country": slot},
        }}
        outside_us = handler.settings_event(app, request, self.system, "user", "device", self.now)
        self.assertIn("United States", outside_us["response"]["outputSpeech"]["text"])
        app.edit_setup.assert_not_called()
        slot["value"] = "U.S."
        accepted = handler.settings_event(app, request, self.system, "user", "device", self.now)
        app.edit_setup.assert_any_call("user", "device", step="country", choice="US")
        self.assertIn("directives", accepted["response"])

    def test_manual_address_event_is_silent_and_writes_only_when_requested(self):
        app = Mock()
        app.settings.return_value = {"status": "idle"}
        request = {"type": handler.USER_EVENT, "token": settings.TOKEN, "arguments": ["settings:manual", "sample street"]}
        result = handler.settings_event(app, request, self.system, "fixture-user", "fixture-device", self.now)
        app.save_address.assert_called_once_with("fixture-user", "sample street", self.now)
        self.assertNotIn("outputSpeech", result["response"])
        self.assertNotIn("sample street", str(result))

    def test_address_permission_denial_has_visual_fallback(self):
        app = Mock()
        app.settings.return_value = {"status": "idle"}
        request = {"type": handler.USER_EVENT, "token": settings.TOKEN, "arguments": ["settings:device"]}
        error = HTTPError(settings.API, 403, "Forbidden", {}, None)
        with patch.object(settings, "alexa_get", side_effect=error):
            result = handler.settings_event(app, request, self.system, "fixture-user", "fixture-device", self.now)

        app.save_address.assert_not_called()
        response = result["response"]
        self.assertNotIn("outputSpeech", response)
        self.assertNotIn("card", response)
        self.assertEqual(response["directives"][0]["datasources"]["settings"]["addressIssue"], "permission")

    def test_address_lookup_distinguishes_missing_address_from_the_wrong_city(self):
        wrong_city = {"addressLine1": "synthetic", "city": "Bellevue", "countryCode": "US"}
        for address, issue in (({}, "missing"), (wrong_city, "unsupported")):
            with self.subTest(issue=issue), patch.object(settings, "alexa_get", return_value=address):
                with self.assertRaises(settings.DeviceAddressIssue) as error:
                    settings.device_address(self.system)
                self.assertEqual(error.exception.issue, issue)

    def test_expired_alexa_authorization_can_be_retried_without_a_permission_change(self):
        error = HTTPError(settings.API, 401, "Unauthorized", {}, None)
        with patch.object(settings, "alexa_get", side_effect=error):
            with self.assertRaisesRegex(ValueError, "reopen this screen"):
                settings.device_address(self.system)

    def test_verified_entitlement_requires_product_and_future_expiry(self):
        product = {
            "productId": "fixture-product", "type": "SUBSCRIPTION", "entitled": "ENTITLED",
            "purchaseMode": "LIVE", "endTime": "2027-01-01T00:00:00Z",
        }
        with patch.object(settings, "alexa_get", return_value={"inSkillProducts": [product]}):
            self.assertEqual(settings.verify_entitlement(self.system, "fixture-product", self.now), "2027-01-01T00:00:00+00:00")
            self.assertIsNone(settings.verify_entitlement(self.system, "other-product", self.now))
            self.assertIsNone(settings.verify_entitlement(
                self.system, "fixture-product", datetime(2027, 1, 1, tzinfo=timezone.utc),
            ))

    def test_verified_subscription_without_expiry_has_a_short_window(self):
        with patch.object(settings, "alexa_get", return_value={"inSkillProducts": [{
            "productId": "fixture", "type": "SUBSCRIPTION", "entitled": "ENTITLED", "purchaseMode": "LIVE",
        }]}):
            self.assertEqual(settings.verify_entitlement(self.system, "fixture", self.now), "2026-12-10T00:10:00+00:00")

    def test_routine_intent_is_silent_and_only_opens_an_active_alert(self):
        app = Mock()
        request = {"type": "IntentRequest", "intent": {"name": "ShowReminderIntent"}}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": ""}):
            app.settings.return_value = {"status": "active", "pickupId": "2026-12-10"}
            response = handler.settings_event(app, request, self.system, "user", "device", self.now)["response"]
            self.assertNotIn("outputSpeech", response)
            self.assertTrue(response["directives"][0]["datasources"]["settings"]["alertOnly"])
            app.settings.return_value = {"status": "completed", "pickupId": "2026-12-10"}
            response = handler.settings_event(app, request, self.system, "user", "device", self.now)["response"]
            self.assertEqual(response, {"shouldEndSession": True})
