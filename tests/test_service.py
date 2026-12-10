import unittest
from copy import deepcopy
from datetime import datetime
import json
from unittest.mock import Mock

from backend import service


ACTIVE = datetime.fromisoformat("2026-12-09T10:00:00-08:00")
USER = "household"
FIRST = "device-first"
SECOND = "device-second"


class FakeStore:
    def __init__(self, user):
        self.user = deepcopy(user)

    def get(self, user_id):
        assert user_id == self.user["userId"]
        return deepcopy(self.user)

    def put(self, old, new):
        if old["revision"] != self.user["revision"]:
            return False
        self.user = deepcopy(new | {"revision": old["revision"] + 1})
        return True

    def acquire_tick(self, _now):
        return True

    def users(self):
        yield deepcopy(self.user)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore({
            "userId": USER, "revision": 1, "devices": [FIRST, SECOND],
            "profile": {
                "premCode": "synthetic",
                "calendarCheckedAt": ACTIVE.isoformat(),
                "pickups": [
                    {"date": "2026-12-10", "recycling": True},
                    {"date": "2026-12-17", "recycling": False},
                ],
                "choreNames": ["Riley", "Jo"],
                "choreAnchor": "2026-12-07",
                "daysBefore": 3,
                "alertTime": "07:30",
            },
        })
        self.send = Mock(return_value={FIRST, SECOND})
        self.app = service.WasteService(self.store, self.send)

    def test_no_entitlement_means_free_even_with_saved_premium_settings(self):
        before_free = datetime.fromisoformat("2026-12-09T08:50:00-08:00")
        state = service.widget_state(self.store.user, FIRST, before_free, self_hosted=False)
        self.assertEqual(state["status"], "idle")
        self.assertNotIn("choreName", state)
        self.assertEqual(state["nextPickupText"], "Next trash and recycling pickup is Thursday, December 10")

    def test_free_completion_stays_on_tapped_device(self):
        self.app.mark_done(USER, FIRST, "2026-12-10", ACTIVE)
        first = service.widget_state(self.store.user, FIRST, ACTIVE, self_hosted=False)
        second = service.widget_state(self.store.user, SECOND, ACTIVE, self_hosted=False)
        self.assertEqual(first["status"], "completed")
        self.assertEqual(second["status"], "active")

    def test_paid_completion_and_rotation_across_devices(self):
        self.store.user["paidUntil"] = "2027-01-01T00:00:00+00:00"
        self.app.mark_done(USER, FIRST, "2026-12-10", ACTIVE)
        for device in (FIRST, SECOND):
            state = service.widget_state(self.store.user, device, ACTIVE, self_hosted=False)
            self.assertEqual(state["status"], "completed")
            self.assertEqual(state["choreName"], "Riley")

    def test_expired_completion_does_not_affect_the_next_pickup(self):
        after = datetime.fromisoformat("2026-12-10T09:00:00-08:00")
        self.app.mark_done(USER, FIRST, "2026-12-10", after)
        self.assertNotIn("completedBy", self.store.user)
        state = service.widget_state(self.store.user, FIRST, after, self_hosted=False)
        self.assertEqual(state["pickupId"], "2026-12-17")
        self.assertEqual(state["status"], "idle")

    def test_scheduler_sends_each_state_once_per_delivery_receipt(self):
        self.app.tick(ACTIVE)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], [FIRST, SECOND])
        self.app.tick(ACTIVE)
        self.send.assert_called_once()

    def test_delivery_to_new_namespace_ignores_unversioned_receipt(self):
        state = service.widget_state(self.store.user, FIRST, ACTIVE)
        previous = json.dumps(state, sort_keys=True)
        self.store.user["delivered"] = {FIRST: previous, SECOND: previous}

        self.app.tick(ACTIVE)

        self.send.assert_called_once_with([FIRST, SECOND], state)

    def test_clearing_settings_removes_household_data_and_resets_registered_tiles(self):
        self.app.clear_settings(USER)
        self.assertNotIn("profile", self.store.user)
        self.app.tick(ACTIVE)
        self.assertEqual(self.send.call_args.args[1]["status"], "idle")
        self.assertEqual(self.send.call_args.args[0], [FIRST, SECOND])

    def test_expired_entitlement_reverts_to_free(self):
        self.store.user["paidUntil"] = ACTIVE.isoformat()
        state = service.widget_state(self.store.user, FIRST, ACTIVE, self_hosted=False)
        self.assertNotIn("choreName", state)

    def test_settings_updates_are_gated_and_inputs_are_validated(self):
        with self.assertRaisesRegex(ValueError, "paid"):
            self.app.save_preferences(USER, "08:00", "2", "Riley, Jo", ACTIVE)
        self.store.user["paidUntil"] = "2027-01-01T00:00:00+00:00"
        self.app.save_preferences(USER, "08:00", "2", "Jo, Riley", ACTIVE)
        profile = self.store.user["profile"]
        self.assertEqual((profile["alertTime"], profile["daysBefore"]), ("08:00", 2))
        self.assertEqual(profile["choreNames"], ["Jo", "Riley"])

    def test_settings_payload_does_not_expose_stored_provider_id(self):
        self.store.user["paidUntil"] = "2027-01-01T00:00:00+00:00"
        data = self.app.settings(USER, FIRST, ACTIVE, "Saved.")
        literal = str(data)
        self.assertNotIn("premCode", literal)
        self.assertNotIn("synthetic", literal)


if __name__ == "__main__":
    unittest.main()
