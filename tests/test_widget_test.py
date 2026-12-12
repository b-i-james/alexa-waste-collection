"""Contract tests for the opt-in Alexa widget test mode."""

import unittest
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
from unittest.mock import Mock, patch

from backend import handler, service, widget_test


NOW = datetime.fromisoformat("2026-12-09T10:00:00-08:00")
USER = "household"
FIRST = "device-first"
SECOND = "device-second"
EXPECTED = hashlib.sha256(json.dumps([USER, FIRST], separators=(",", ":")).encode()).hexdigest()


class FakeStore:
    def __init__(self):
        self.rows = {USER: {
            "userId": USER, "revision": 1, "devices": [FIRST, SECOND],
            "profile": {
                "premCode": "synthetic",
                "calendarCheckedAt": NOW.isoformat(),
                "pickups": [{"date": "2026-12-10", "recycling": True}],
            },
        }}

    def get(self, user_id):
        return deepcopy(self.rows.get(user_id, {"userId": user_id, "revision": 0}))

    def put(self, old, new):
        current = self.rows.get(old["userId"], {"userId": old["userId"], "revision": 0})
        if old["revision"] != current["revision"]:
            return False
        self.rows[old["userId"]] = deepcopy(new | {"revision": old["revision"] + 1})
        return True

    @property
    def user(self):
        return self.rows[USER]

    def users(self, phase, can_continue, eligible):
        current = deepcopy(self.user)
        if can_continue() and eligible(current):
            yield current

    def acquire_tick(self, _now, phase="delivery"):
        return True

    def try_acquire_delivery(self, _user_id):
        return "test-delivery-lease"

    def release_delivery(self, _user_id, _token):
        pass


class WidgetTestModeTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore()
        self.send = Mock(side_effect=lambda devices, _: set(devices))
        self.app = service.WasteService(self.store, self.send, widget_tests=True)

    def test_pairing_rejects_wrong_household_and_device_before_target(self):
        self.store.rows["other"] = {"userId": "other", "revision": 1, "devices": ["other-device"]}
        widget_test.command(self.app, "pair", NOW, expected_target_hash=EXPECTED)
        self.assertFalse(widget_test.pair_from_settings(self.app, "other", "other-device", NOW))
        self.assertFalse(widget_test.pair_from_settings(self.app, USER, SECOND, NOW))
        self.assertEqual(widget_test.command(self.app, "status", NOW)["status"], "pairing")
        self.assertTrue(widget_test.pair_from_settings(self.app, USER, FIRST, NOW))
        self.assertEqual(widget_test.command(self.app, "status", NOW)["status"], "paired")

    def test_unscoped_window_and_legacy_target_fail_closed(self):
        self.store.rows[widget_test.CONTROL_KEY] = {"userId": widget_test.CONTROL_KEY, "revision": 1,
            "pairUntil": (NOW + timedelta(minutes=5)).isoformat(), "pairSource": "settings"}
        self.assertFalse(widget_test.pair_from_settings(self.app, USER, FIRST, NOW))
        self.assertEqual(widget_test.command(self.app, "status", NOW)["status"], "unpaired")
        self.store.rows[widget_test.CONTROL_KEY] = {"userId": widget_test.CONTROL_KEY, "revision": 1,
            "target": {"userId": USER, "deviceId": FIRST}}
        self.assertEqual(widget_test.command(self.app, "fire", NOW)["status"], "unpaired")
        self.send.assert_not_called()

    def test_pair_requires_valid_expected_fingerprint(self):
        for value in (None, "", "0" * 63, "G" * 64):
            self.assertEqual(widget_test.command(self.app, "pair", NOW, expected_target_hash=value), {"status": "invalid"})

    def test_pair_command_and_settings_pair_register_only_this_device(self):
        result = widget_test.command(self.app, "pair", NOW, expected_target_hash=EXPECTED)
        self.assertEqual(result["status"], "pairing")

        paired = widget_test.pair_from_settings(self.app, USER, FIRST, NOW)
        self.assertTrue(paired)
        self.assertEqual(widget_test.command(self.app, "status", NOW)["status"], "paired")
        self.send.assert_not_called()

    def test_install_pairing_binds_only_the_first_install_and_sends_the_real_schedule(self):
        widget_test.command(self.app, "pair-install", NOW, expected_target_hash=EXPECTED)
        self.assertFalse(widget_test.pair_from_settings(self.app, USER, SECOND, NOW))
        installed = {
            "context": {"System": {
                "application": {"applicationId": "development-skill"},
                "user": {"userId": USER},
                "device": {"deviceId": FIRST},
            }},
            "request": {"type": handler.INSTALLED},
        }
        with patch.dict("os.environ", {"WASTE_TABLE_NAME": "fixture", "ALEXA_SKILL_ID": "development-skill"}):
            with patch.object(handler, "service", return_value=self.app):
                with patch.object(handler, "datetime", wraps=datetime) as clock:
                    clock.now.return_value = NOW
                    handler.lambda_handler(installed, None)
        self.assertFalse(widget_test.pair_device(self.app, USER, SECOND, NOW, source="install"))
        self.assertEqual(widget_test.command(self.app, "status", NOW)["status"], "paired")
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], [FIRST])
        self.assertEqual(self.send.call_args.args[1]["pickupId"], "2026-12-10")

    def test_fire_is_device_scoped_and_publishes_synthetic_active_state(self):
        widget_test.command(self.app, "pair", NOW, expected_target_hash=EXPECTED)
        widget_test.pair_from_settings(self.app, USER, FIRST, NOW)
        self.app.self_hosted = True

        result = widget_test.command(self.app, "fire", NOW)

        self.assertEqual(result["status"], "active")
        self.send.assert_called_once()
        devices, state = self.send.call_args.args
        self.assertEqual(devices, [FIRST])
        self.assertEqual(state["status"], "active")
        self.assertTrue(state["pickupId"].startswith("widget-test-"))
        self.assertTrue(result["deliveryConfirmed"])
        self.assertNotRegex(state["pickupId"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertNotIn(SECOND, self.store.user["delivered"])
        self.assertEqual(self.store.user["profile"]["pickups"], [
            {"date": "2026-12-10", "recycling": True}
        ])

    def test_cancel_last_active_test_returns_to_paired_state(self):
        widget_test.command(self.app, "pair", NOW, expected_target_hash=EXPECTED)
        widget_test.pair_from_settings(self.app, USER, FIRST, NOW)
        widget_test.command(self.app, "fire", NOW)

        result = widget_test.command(self.app, "cancel", NOW)

        self.assertEqual(result["status"], "paired")

    def test_test_completion_rejects_wrong_device_and_correct_completion_is_ephemeral(self):
        widget_test.command(self.app, "pair", NOW, expected_target_hash=EXPECTED)
        widget_test.pair_from_settings(self.app, USER, FIRST, NOW)
        widget_test.command(self.app, "fire", NOW)
        test_id = self.send.call_args.args[1]["pickupId"]
        completed_before = deepcopy(self.store.user.get("completedBy", {}))

        self.assertFalse(self.app.complete_and_publish(USER, SECOND, test_id, NOW))
        self.assertTrue(self.app.complete_and_publish(USER, FIRST, test_id, NOW))
        self.assertEqual(self.send.call_args.args[0], [FIRST])
        self.assertEqual(self.send.call_args.args[1]["pickupId"], "2026-12-10")

        state = service.widget_state(self.store.user, FIRST, NOW, self_hosted=True)
        self.assertEqual(state["pickupId"], "2026-12-10")
        self.assertEqual(state["status"], "active")
        self.assertEqual(self.store.user.get("completedBy", {}), completed_before)
        self.assertEqual(self.store.user["profile"]["pickups"][0]["date"], "2026-12-10")

    def test_expired_test_restores_regular_delivery_on_the_scheduler(self):
        widget_test.command(self.app, "pair", NOW, expected_target_hash=EXPECTED)
        widget_test.pair_from_settings(self.app, USER, FIRST, NOW)
        widget_test.command(self.app, "fire", NOW)
        test_id = self.send.call_args.args[1]["pickupId"]
        expired_at = NOW + timedelta(minutes=30)

        self.app.tick(expired_at)

        self.assertNotEqual(self.send.call_args.args[1]["pickupId"], test_id)
        self.assertEqual(widget_test.command(self.app, "status", expired_at)["status"], "paired")
        self.assertFalse(self.app.complete_and_publish(USER, FIRST, test_id, expired_at))

    def test_operator_endpoint_is_disabled_by_default_and_rejects_alexa_envelopes(self):
        event = {"action": "widget-test", "command": "fire"}
        with patch.dict("os.environ", {"WASTE_TABLE_NAME": "fixture"}, clear=True):
            self.assertEqual(handler.operator_handler(event, None), {"status": "disabled"})
        with patch.dict("os.environ", {"WASTE_TABLE_NAME": "fixture", "WASTE_WIDGET_TEST_ENABLED": "true"}, clear=True):
            self.assertEqual(handler.operator_handler(event | {"context": {}}, None), {"status": "invalid"})


if __name__ == "__main__":
    unittest.main()
