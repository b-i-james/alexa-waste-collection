from datetime import datetime, timezone
import os
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from backend import commerce, handler, service, settings


class AlexaSetupTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, tzinfo=timezone.utc)
        self.system = {"device": {"deviceId": "fixture", "supportedInterfaces": {"Alexa.Presentation.APL": {}}}}

    def test_setup_by_voice_explains_us_only_and_accepts_us(self):
        app = Mock()
        app.settings.return_value = {"status": "idle", "setupStep": "address"}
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

    def test_first_time_setup_uses_full_saved_alexa_address_outside_seattle(self):
        app = Mock()
        app.settings.return_value = {"status": "idle"}
        app.accept_setup_address.return_value = True
        request = {"type": handler.USER_EVENT, "token": settings.TOKEN,
                   "arguments": ["settings:setup-address-device"]}
        with patch.object(settings, "alexa_get", return_value={
            "countryCode": "US", "stateOrRegion": "TX", "city": "San Antonio",
            "addressLine1": "42 Synthetic Lane", "postalCode": "78205",
        }):
            result = handler.settings_event(app, request, self.system, "user", "device", self.now)
        app.accept_setup_address.assert_called_once_with(
            "user", "device", {"street": "42 Synthetic Lane", "city": "San Antonio", "region": "TX", "zip": "78205"},
            self.now,
        )
        app.publish.assert_called_once_with("user", self.now)
        self.assertNotIn("outputSpeech", result["response"])
        self.assertNotIn("Synthetic Lane", str(result))

    def test_gift_redemption_is_touch_gated_and_never_echoes_the_code(self):
        app = Mock(gift_codes_enabled=True)
        app.settings.return_value = {
            "status": "idle", "premium": True, "amazonSubscriber": False,
            "complimentaryUntil": "2027-12-10T00:00:00+00:00",
        }
        request = {
            "type": handler.USER_EVENT, "token": settings.TOKEN,
            "arguments": ["settings:redeem"], "components": {"giftCodeField": "ABCD-EFGH"},
        }
        result = handler.settings_event(app, request, self.system, "user", "device", self.now)
        app.redeem_code.assert_called_once_with("user", "ABCD-EFGH", self.now)
        self.assertNotIn("outputSpeech", result["response"])
        self.assertNotIn("ABCD-EFGH", str(result))
        payload = result["response"]["directives"][0]["datasources"]["settings"]
        app.settings.assert_called_with("user", "device", self.now, "Garbage Day Plus is unlocked for one year. No subscription was started.")
        self.assertTrue(payload["premium"])
        self.assertFalse(payload["subscriptionManageable"])
        self.assertEqual(payload["complimentaryUntil"], "2027-12-10T00:00:00+00:00")

    def test_gift_redemption_is_disabled_by_default_and_rejects_missing_code(self):
        request = {
            "type": handler.USER_EVENT, "token": settings.TOKEN,
            "arguments": ["settings:redeem"], "components": {"giftCodeField": "ABCD-EFGH"},
        }
        for enabled, components in ((False, request["components"]), (True, {})):
            with self.subTest(enabled=enabled), patch.object(settings, "render", wraps=settings.render):
                app = Mock(gift_codes_enabled=enabled)
                app.settings.return_value = {"status": "idle"}
                result = handler.settings_event(app, request | {"components": components}, self.system, "user", "device", self.now)
                app.redeem_code.assert_not_called()
                self.assertNotIn("ABCD-EFGH", str(result))

    def test_subscription_manage_action_requires_amazon_entitlement(self):
        product = "amzn1.adg.product.fixture"
        request = {"type": handler.USER_EVENT, "token": settings.TOKEN, "arguments": ["settings:manage"]}
        app = Mock(self_hosted=False)
        app.settings.return_value = {"status": "idle", "premium": True, "amazonSubscriber": False}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": product}), patch.object(
            settings, "verify_subscription", return_value=settings.Subscription(mode_supported=True),
        ):
            result = handler.settings_event(app, request, self.system | {"apiAccessToken": "token"}, "user", "device", self.now)
        self.assertEqual(result["response"]["directives"][0]["type"], "Alexa.Presentation.APL.RenderDocument")

    def test_settings_distinguish_complimentary_access_from_amazon_subscription(self):
        store = Mock()
        store.get.return_value = {"complimentaryUntil": "2027-12-10T00:00:00+00:00"}
        app = service.WasteService(store, Mock())
        state = {"addressConfigured": True, "status": "idle"}
        with patch.object(service, "profile_for_device", return_value={}), patch.object(
            service, "widget_state", return_value=state,
        ):
            gift = app.settings("user", "device", self.now)
            self.assertTrue(gift["premium"])
            self.assertFalse(gift["amazonSubscriber"])
            self.assertEqual(gift["complimentaryUntil"], "2027-12-10T00:00:00+00:00")
            store.get.return_value = {
                "paidUntil": "2027-12-10T00:00:00+00:00",
                "complimentaryUntil": "2027-12-10T00:00:00+00:00",
            }
            subscriber = app.settings("user", "device", self.now)
        self.assertTrue(subscriber["amazonSubscriber"])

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
        with patch.object(settings, "alexa_get", return_value=product):
            self.assertEqual(settings.verify_subscription(self.system, "fixture-product", self.now).paid_until,
                             "2027-01-01T00:00:00+00:00")
            self.assertIsNone(settings.verify_subscription(
                self.system, "fixture-product", datetime(2027, 1, 1, tzinfo=timezone.utc),
            ).paid_until)

    def test_entitlement_without_expiry_cannot_extend_paid_access(self):
        product = {
            "productId": "fixture", "type": "SUBSCRIPTION", "entitled": "ENTITLED", "purchaseMode": "LIVE",
        }
        with patch.object(settings, "alexa_get", return_value=product):
            with self.assertRaisesRegex(ValueError, "subscription expiry"):
                settings.verify_subscription(self.system, "fixture", self.now)

    def test_purchase_button_requires_amazon_to_confirm_purchasability(self):
        app = Mock(self_hosted=False)
        app.settings.return_value = {"status": "idle", "premium": False, "amazonSubscriber": False}
        product = "amzn1.adg.product.fixture"
        request = {"type": handler.USER_EVENT, "token": settings.TOKEN, "arguments": ["settings:buy"]}
        system = self.system | {"apiAccessToken": "test-token"}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": product}), patch.object(
            settings, "verify_subscription", return_value=settings.Subscription(purchasable=True),
        ) as verify:
            response = handler.settings_event(app, request, system, "user", "device", self.now)["response"]
            self.assertEqual(response, {"directives": [commerce.directive("Buy", product)], "shouldEndSession": True})
            verify.return_value = settings.Subscription(paid_until="2027-01-01T00:00:00+00:00")
            response = handler.settings_event(app, request, system, "user", "device", self.now)["response"]
            self.assertEqual(response["directives"][0]["type"], "Alexa.Presentation.APL.RenderDocument")

    def test_purchase_callback_requires_verified_entitlement_to_unlock_sync(self):
        app = Mock(self_hosted=False)
        app.settings.return_value = {"status": "idle", "premium": False, "amazonSubscriber": False}
        product = "amzn1.adg.product.fixture"
        system = self.system | {"apiAccessToken": "test-token"}
        request = {"type": "Connections.Response", "name": "Buy", "status": {"code": "200"},
                   "token": commerce.directive("Buy", product)["token"],
                   "payload": {"productId": product, "purchaseResult": "ACCEPTED"}}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": product}), patch.object(
            settings, "verify_subscription", return_value=settings.Subscription(),
        ) as verify:
            result = handler.settings_event(app, request, system, "user", "device", self.now)
            self.assertNotIn("Done sync is on", str(result))
            app.set_entitlement.assert_called_once_with("user", None, purchasable=False)
            expiry = "2027-01-01T00:00:00+00:00"
            verify.return_value = settings.Subscription(paid_until=expiry)
            app.settings.return_value.update(premium=True, amazonSubscriber=True)
            result = handler.settings_event(app, request, system, "user", "device", self.now)
            app.settings.assert_called_with("user", "device", self.now, "Done sync is on across your Echo Shows.")
            self.assertTrue(result["response"]["directives"][0]["datasources"]["settings"]["subscriptionManageable"])
            app.set_entitlement.assert_called_with("user", expiry, purchasable=False)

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

class VoiceCommerceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, tzinfo=timezone.utc)
        self.product = "amzn1.adg.product.fixture"
        self.system = {"device": {"deviceId": "fixture", "supportedInterfaces": {}}, "apiAccessToken": "token"}
        self.app = Mock(self_hosted=False)
        self.app.settings.return_value = {"status": "idle", "premium": False}

    def intent(self, name):
        return {"type": "IntentRequest", "intent": {"name": name}}

    def test_voice_buy_and_cancel_use_amazon_flows(self):
        responses = (
            ("BuySubscriptionIntent", "Buy", settings.Subscription(purchasable=True, mode_supported=True)),
            ("CancelSubscriptionIntent", "Cancel", settings.Subscription(paid_until="2027-12-10T00:00:00+00:00", mode_supported=True)),
            ("RefundSubscriptionIntent", "Cancel", settings.Subscription(paid_until="2027-12-10T00:00:00+00:00", mode_supported=True)),
        )
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": self.product}):
            for name, action, offer in responses:
                with self.subTest(name=name), patch.object(settings, "verify_subscription", return_value=offer):
                    result = handler.settings_event(self.app, self.intent(name), self.system, "user", "device", self.now)
                    self.assertEqual(result["response"]["directives"], [commerce.directive(action, self.product)])

    def test_unavailable_voice_purchase_and_help_are_spoken(self):
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": ""}):
            for name in ("BuySubscriptionIntent", "AMAZON.HelpIntent", "SetupCollectionIntent"):
                with self.subTest(name=name):
                    response = handler.settings_event(self.app, self.intent(name), self.system, "user", "device", self.now)["response"]
                    self.assertTrue(response["outputSpeech"]["text"])
            for name in ("AMAZON.CancelIntent", "AMAZON.StopIntent", "ShowReminderIntent"):
                self.assertNotIn("outputSpeech", handler.settings_event(self.app, self.intent(name), self.system, "user", "device", self.now)["response"])

    def test_failed_callback_has_recovery_for_display_and_voice(self):
        request = {"type": "Connections.Response", "name": "Buy", "token": commerce.directive("Buy", self.product)["token"], "status": {"code": "500"}, "payload": {}}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": self.product}):
            voice = handler.settings_event(self.app, request, self.system, "user", "device", self.now)["response"]
            self.assertIn("could not", voice["outputSpeech"]["text"].lower())
            display = self.system | {"device": {"supportedInterfaces": {"Alexa.Presentation.APL": {}}}}
            visual = handler.settings_event(self.app, request, display, "user", "device", self.now)["response"]
            self.assertEqual(visual["directives"][0]["type"], "Alexa.Presentation.APL.RenderDocument")
            self.assertIn("could not", self.app.settings.call_args.args[3].lower())

    def test_cancel_refund_obey_purchase_mode_gate(self):
        item = {"productId": self.product, "type": "SUBSCRIPTION", "entitled": "NOT_ENTITLED", "purchaseMode": "TEST"}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": self.product, "WASTE_ALLOW_TEST_ISP": "false"}), patch.object(settings, "alexa_get", return_value=item):
            result = handler.settings_event(self.app, self.intent("RefundSubscriptionIntent"), self.system, "user", "device", self.now)
            self.assertNotIn("directives", result["response"])
            with patch.dict(os.environ, {"WASTE_ALLOW_TEST_ISP": "true"}):
                result = handler.settings_event(self.app, self.intent("RefundSubscriptionIntent"), self.system, "user", "device", self.now)
                self.assertNotIn("directives", result["response"])

    def test_voice_refund_only_runs_for_verified_amazon_paid_entitlement(self):
        item = {
            "productId": self.product, "type": "SUBSCRIPTION", "entitled": "ENTITLED",
            "purchaseMode": "LIVE", "endTime": "2027-12-10T00:00:00Z",
        }
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": self.product}), patch.object(settings, "alexa_get", return_value=item):
            result = handler.settings_event(self.app, self.intent("RefundSubscriptionIntent"), self.system, "user", "device", self.now)
        self.assertEqual(result["response"]["directives"][0]["name"], "Cancel")

    def test_complimentary_access_does_not_offer_voice_or_touch_amazon_purchase(self):
        self.app.store = Mock()
        self.app.store.get.return_value = {"complimentaryUntil": "2027-12-10T00:00:00+00:00"}
        self.app.settings.return_value = {"status": "idle", "premium": True, "complimentaryUntil": "2027-12-10T00:00:00+00:00"}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": self.product}), patch.object(
            settings, "verify_subscription", return_value=settings.Subscription(purchasable=True, mode_supported=True),
        ):
            voice = handler.settings_event(self.app, self.intent("BuySubscriptionIntent"), self.system, "user", "device", self.now)
            touch = handler.settings_event(
                self.app,
                {"type": handler.USER_EVENT, "token": settings.TOKEN, "arguments": ["settings:buy"]},
                self.system, "user", "device", self.now,
            )
        for result in (voice, touch):
            directives = result["response"].get("directives", [])
            self.assertNotIn(commerce.directive("Buy", self.product), directives)

    def test_voice_callback_continues_without_claiming_unverified_purchase(self):
        request = {"type": "Connections.Response", "name": "Buy", "token": commerce.directive("Buy", self.product)["token"], "status": {"code": "200"}, "payload": {"productId": self.product, "purchaseResult": "ACCEPTED"}}
        with patch.dict(os.environ, {"WASTE_PRODUCT_ID": self.product}), patch.object(settings, "verify_subscription", return_value=settings.Subscription()):
            response = handler.settings_event(self.app, request, self.system, "user", "device", self.now)["response"]
            self.assertIn("continue", response["outputSpeech"]["text"].lower())
            self.assertNotIn("sync is on", response["outputSpeech"]["text"].lower())
