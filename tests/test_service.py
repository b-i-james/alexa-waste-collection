import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
import json
from unittest.mock import Mock, patch
from types import SimpleNamespace

from backend import service


ACTIVE = datetime.fromisoformat("2026-12-09T10:00:00-08:00")
PICKUP_DAY = datetime.fromisoformat("2026-12-10T08:59:00-08:00")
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

    def try_acquire_provider(self, user_id):
        return None if getattr(self, "provider_locked", False) else "provider-lease"

    def release_provider(self, user_id, token):
        assert token == "provider-lease"

    def acquire_tick(self, _now, phase="delivery"):
        return True

    def try_acquire_delivery(self, user_id):
        assert user_id == self.user["userId"]
        return "test-delivery-lease"

    def release_delivery(self, user_id, token):
        assert (user_id, token) == (self.user["userId"], "test-delivery-lease")

    def users(self, phase, can_continue, eligible):
        current = deepcopy(self.user)
        if can_continue() and eligible(current):
            yield current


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

    def test_clear_fences_inflight_address_and_preferences(self):
        stale = service.WasteService(self.store, self.send)
        self.assertTrue(stale.authorize_request(USER, "2026-12-09T18:00:00Z"))
        self.app.clear_settings(USER)
        schedule = SimpleNamespace(pickups=(service.seattle.Pickup(service.date(2026, 12, 10), True, False),))
        stale.lookup = Mock(return_value=schedule)
        with self.assertRaisesRegex(ValueError, "Settings were cleared"):
            stale.save_address(USER, "123 Main Street", ACTIVE)
        with self.assertRaisesRegex(ValueError, "Settings were cleared"):
            stale.save_preferences(USER, "08:00", "2", "Jo", ACTIVE)
        self.assertNotIn("profile", self.store.user)
        self.assertEqual(self.store.user["settingsGeneration"], 1)

    def test_clear_during_lookup_fences_direct_save(self):
        schedule = SimpleNamespace(pickups=(service.seattle.Pickup(service.date(2026, 12, 10), True, False),))
        def lookup(**kwargs):
            self.app.clear_settings(USER)
            return schedule
        self.app.lookup = lookup
        with self.assertRaisesRegex(ValueError, "Settings were cleared"):
            self.app.save_address(USER, "123 Main Street", ACTIVE)
        self.assertNotIn("profile", self.store.user)

    def test_no_entitlement_means_free_even_with_saved_premium_settings(self):
        before_free = datetime.fromisoformat("2026-12-09T08:50:00-08:00")
        state = service.widget_state(self.store.user, FIRST, before_free, self_hosted=False)
        self.assertEqual(state["status"], "idle")
        self.assertNotIn("choreName", state)
        self.assertEqual(state["nextPickupText"], "Next trash and recycling pickup is Thursday, December 10")
        self.assertTrue(state["addressConfigured"])

    def test_idle_widget_can_tell_when_address_has_not_been_saved(self):
        state = service.widget_state({}, FIRST, ACTIVE)
        self.assertFalse(state["addressConfigured"])

    def test_national_profile_uses_pickup_local_time(self):
        self.store.user["profile"]["timezone"] = "America/New_York"
        local_before_cutoff = datetime.fromisoformat("2026-12-10T13:59:00+00:00")
        local_after_cutoff = datetime.fromisoformat("2026-12-10T14:00:00+00:00")
        self.assertEqual(self.app.pickup_routine(USER, FIRST, local_before_cutoff),
                         "Don't forget to take out the trash and recycling!")
        self.assertIsNone(self.app.pickup_routine(USER, FIRST, local_after_cutoff))
        self.assertEqual(service.widget_state(self.store.user, FIRST, local_after_cutoff)["pickupId"], "2026-12-17")

    def test_country_gate_draft_and_encrypted_provider_lookup(self):
        self.store.user.pop("profile")
        cipher = Mock()
        cipher.encrypt.return_value = "opaque"
        cipher.decrypt.return_value = {"house_number": "42", "street_name": "Synthetic Lane", "zipcode": "15201"}
        self.app.provider_cipher = cipher
        self.assertEqual(self.app.settings(USER, FIRST, ACTIVE)["setupStep"], "country")
        with self.assertRaisesRegex(ValueError, "United States"):
            self.app.edit_setup(USER, FIRST, step="country", choice="other")
        self.app.edit_setup(USER, FIRST, step="country", choice="US")
        self.assertEqual(self.app.settings(USER, SECOND, ACTIVE)["setupStep"], "country")
        self.assertEqual(self.app.settings(USER, FIRST, ACTIVE)["setupStep"], "address")
        address = {"street": "42 Synthetic Lane", "city": "Pittsburgh", "region": "PA", "zip": "15201"}
        schedule = SimpleNamespace(pickups=(service.seattle.Pickup(service.date(2026, 12, 10), True, False),))
        with patch("backend.us_sources.get_collections", return_value=schedule) as provider:
            self.assertTrue(self.app.accept_setup_address(USER, FIRST, address, ACTIVE))
            provider.assert_called_once_with("pgh_st", cipher.decrypt.return_value, "America/New_York")
            profile = self.store.user["profile"]
            self.assertEqual(profile["providerConfig"], "opaque")
            self.assertNotIn("Synthetic Lane", json.dumps(self.store.user))
            self.assertTrue(self.app.settings(USER, FIRST, ACTIVE)["addressConfigured"])
            self.assertNotIn("setupStep", self.app.settings(USER, FIRST, ACTIVE))
            self.app.refresh_calendar(USER, profile, ACTIVE)
            cipher.decrypt.assert_called_once_with(USER, "city-of-pittsburgh", "opaque")

    def test_address_based_choices_only_offer_local_providers_and_manual_fallback(self):
        self.store.user.pop("profile")
        self.app.provider_cipher = Mock()
        self.app.edit_setup(USER, FIRST, step="country", choice="US")
        address = {"street": "42 Synthetic Lane", "city": "Austin", "region": "TX", "zip": "78701"}
        with patch("backend.service.setup_address.local_providers",
                   return_value=["city-of-austin-tx", "waste-connections"]):
            self.assertFalse(self.app.accept_setup_address(USER, FIRST, address, ACTIVE))
        view = self.app.settings(USER, FIRST, ACTIVE)
        self.assertEqual(view["setupStep"], "provider")
        self.assertEqual([item["id"] for item in view["setupOptions"]],
                         ["city-of-austin-tx", "waste-connections", "manual"])
        self.assertNotIn("Synthetic Lane", json.dumps(self.store.user))
        with self.assertRaises(ValueError):
            self.app.edit_setup(USER, FIRST, step="provider", choice="city-of-san-antonio")

    def test_unmatched_address_can_use_a_calendar_link_or_manual_schedule(self):
        self.store.user.pop("profile")
        self.app.provider_cipher = Mock()
        self.app.edit_setup(USER, FIRST, step="country", choice="US")
        address = {"street": "42 Synthetic Lane", "city": "Blackrock", "region": "AK", "zip": "99701"}
        self.assertFalse(self.app.accept_setup_address(USER, FIRST, address, ACTIVE))
        view = self.app.settings(USER, FIRST, ACTIVE)
        self.assertEqual(view["setupStep"], "provider")
        self.assertEqual([item["id"] for item in view["setupOptions"]], ["recollect", "manual"])
        self.app.edit_setup(USER, FIRST, back=True)
        self.assertEqual(self.app.settings(USER, FIRST, ACTIVE)["setupStep"], "address")

    def test_one_calendar_provider_asks_only_for_its_calendar_url(self):
        self.store.user.pop("profile")
        self.app.provider_cipher = Mock()
        self.app.edit_setup(USER, FIRST, step="country", choice="US")
        address = {"street": "42 Synthetic Lane", "city": "Austin", "region": "TX", "zip": "78701"}
        with patch("backend.service.setup_address.local_providers", return_value=["city-of-austin-tx"]):
            self.assertFalse(self.app.accept_setup_address(USER, FIRST, address, ACTIVE))
        view = self.app.settings(USER, FIRST, ACTIVE)
        self.assertEqual(view["setupStep"], "details")
        self.assertEqual([field["id"] for field in view["setupFields"]], ["url"])
        self.assertNotIn("Synthetic Lane", json.dumps(self.store.user))
        self.app.edit_setup(USER, FIRST, back=True)
        self.assertEqual(self.app.settings(USER, FIRST, ACTIVE)["setupStep"], "address")

    def test_existing_seattle_profile_can_cancel_provider_change(self):
        self.app.edit_setup(USER, FIRST, start=True)
        self.assertEqual(self.app.settings(USER, FIRST, ACTIVE)["setupStep"], "country")
        self.app.edit_setup(USER, FIRST, cancel=True)
        self.assertNotIn("setupStep", self.app.settings(USER, FIRST, ACTIVE))
        self.assertTrue(self.app.settings(USER, FIRST, ACTIVE)["useSeattleAddress"])

    def test_manual_setup_is_free_per_device_and_syncs_only_while_entitled(self):
        self.store.user.pop("profile")
        self.app.edit_setup(USER, FIRST, step="country", choice="US")
        self.app.edit_setup(USER, FIRST, skip_address=True)
        self.assertTrue(self.app.settings(USER, FIRST, ACTIVE)["setupManual"])
        self.app.save_setup(USER, FIRST, "manual", {
            "setupField0": "2026-12-10", "setupField2": "2026-12-10",
            "setupField3": "2", "setupField6": "Alaska",
        }, ACTIVE)
        self.store.user["manualByDevice"][FIRST]["rules"]["recycling"]["interval_weeks"] = Decimal(2)
        state = service.widget_state(self.store.user, FIRST, ACTIVE)
        self.assertTrue(state["recycling"])
        self.assertTrue(state["addressConfigured"])
        self.assertFalse(service.widget_state(self.store.user, SECOND, ACTIVE)["addressConfigured"])
        self.assertTrue(self.app.mark_done(USER, FIRST, "2026-12-10", ACTIVE))
        self.assertEqual(service.widget_state(self.store.user, FIRST, ACTIVE)["status"], "completed")
        self.app.set_entitlement(USER, (ACTIVE + timedelta(days=1)).isoformat())
        self.assertEqual(service.widget_state(self.store.user, SECOND, ACTIVE)["status"], "active")
        self.assertTrue(self.app.mark_done(USER, SECOND, "2026-12-10", ACTIVE))
        self.assertEqual(service.widget_state(self.store.user, FIRST, ACTIVE)["status"], "completed")
        self.app.set_entitlement(USER, ACTIVE.isoformat())
        self.assertFalse(service.widget_state(self.store.user, SECOND, ACTIVE)["addressConfigured"])
        self.app.clear_settings(USER, FIRST, ACTIVE)
        self.assertFalse(service.widget_state(self.store.user, FIRST, ACTIVE)["addressConfigured"])

    def test_legacy_pickup_rows_default_to_trash_and_no_food_yard(self):
        state = service.widget_state(self.store.user, FIRST, ACTIVE)
        self.assertTrue(state["garbage"])
        self.assertFalse(state["foodYard"])

    def test_provider_material_names_flow_into_display_state_without_changing_stream_ids(self):
        self.store.user["profile"]["materialNames"] = {
            "trash": "Garbage", "recycling": "Blue cart", "foodYard": "Organics",
        }
        self.store.user["profile"]["pickups"] = [
            {"date": "2026-12-10", "garbage": True, "recycling": False, "foodYard": False},
        ]
        state = service.widget_state(self.store.user, FIRST, ACTIVE)
        self.assertEqual(state["binStages"], {"trash": "open"})
        self.assertEqual(state["pickupScopeText"], "Next Garbage pickup")
        self.assertEqual(state["pickupActionText"], "Take out Garbage")
        self.assertEqual(state["binNameLabels"], {"trash": "Garbage"})

    def test_recycling_only_and_food_yard_only_dates_do_not_speak_trash_routine(self):
        for material_row in (
            {"date": "2026-12-10", "garbage": False, "recycling": True},
            {"date": "2026-12-10", "garbage": False, "foodYard": True},
        ):
            with self.subTest(material_row=material_row):
                self.store.user["profile"]["pickups"] = [material_row]
                self.assertIsNone(self.app.pickup_routine(USER, FIRST, PICKUP_DAY))

    def test_delivery_continues_after_a_household_failure(self):
        first = self.store.user
        second = first | {"userId": "next-household", "profile": {}}
        now = ACTIVE + timedelta(hours=6)
        with (
            patch.object(self.store, "users", return_value=[first, second]),
            patch.object(self.app, "publish", side_effect=[RuntimeError("private detail"), None]) as publish,
            self.assertLogs(service.LOGGER, level="WARNING") as logs,
        ):
            self.app.tick(now)
        self.assertEqual([call.args[0] for call in publish.call_args_list], [USER, "next-household"])
        self.assertNotIn("private detail", " ".join(logs.output))

    def test_provider_failure_is_backed_off_and_delivery_is_independent(self):
        now = ACTIVE + timedelta(hours=6)
        with patch.object(self.app, "refresh_calendar", side_effect=RuntimeError("failed")) as refresh:
            self.app.tick(now, "provider")
            self.app.tick(now + timedelta(minutes=1), "provider")
            self.assertEqual(refresh.call_count, 1)
            self.app.tick(now, "delivery")
            self.assertTrue(self.send.called)
            self.app.tick(now + timedelta(hours=1), "provider")
            self.assertEqual(refresh.call_count, 2)

    def test_phases_are_isolated(self):
        with patch.object(self.store, "users", return_value=[]) as users:
            self.app.tick(ACTIVE, "delivery")
            self.app.tick(ACTIVE, "provider")
        self.assertEqual([call.args[0] for call in users.call_args_list], ["delivery", "provider"])

    def test_time_budget_is_phase_specific(self):
        with patch.object(self.store, "users", return_value=[]) as users:
            self.app.tick(ACTIVE, "delivery", lambda: 10000)
            self.assertFalse(users.call_args.args[1]())
            self.app.tick(ACTIVE, "provider", lambda: 25000)
            self.assertFalse(users.call_args.args[1]())
            self.app.tick(ACTIVE, "provider", lambda: 25001)
            self.assertTrue(users.call_args.args[1]())

    def test_current_receipts_skip_delivery_lease_and_provider_lookup(self):
        self.app.tick(ACTIVE, "delivery")
        with patch.object(self.store, "try_acquire_delivery", wraps=self.store.try_acquire_delivery) as lease:
            self.app.tick(ACTIVE, "delivery")
        lease.assert_not_called()
        with patch.object(self.store, "try_acquire_delivery", wraps=self.store.try_acquire_delivery) as lease:
            self.app.tick(ACTIVE, "provider")
        lease.assert_not_called()

    def test_provider_result_preserves_concurrent_completion_and_retries_cas(self):
        now = ACTIVE + timedelta(hours=6)
        original_put = self.store.put
        calls = []
        def put(old, new):
            calls.append(1)
            if len(calls) == 2:
                self.store.user = self.store.user | {"revision": self.store.user["revision"] + 1,
                                                      "completedBy": {FIRST: "2026-12-10"}}
                return False
            return original_put(old, new)
        with patch.object(self.store, "put", side_effect=put), patch.object(
            self.app, "refresh_calendar", return_value={"calendarCheckedAt": now.isoformat()}
        ):
            self.app.tick(now, "provider")
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.store.user["completedBy"], {FIRST: "2026-12-10"})
        self.assertEqual(self.store.user["profile"]["calendarCheckedAt"], now.isoformat())

    def test_provider_result_does_not_replace_changed_address(self):
        now = ACTIVE + timedelta(hours=6)
        def lookup(user_id, profile, when):
            self.assertEqual(profile["premCode"], "synthetic")
            self.store.user["profile"] = self.store.user["profile"] | {"premCode": "new-address"}
            self.store.user["revision"] += 1
            return {"premCode": "synthetic", "calendarCheckedAt": now.isoformat()}
        with patch.object(self.app, "refresh_calendar", side_effect=lookup):
            self.app.tick(now, "provider")
        self.assertEqual(self.store.user["profile"]["premCode"], "new-address")
        self.assertEqual(self.store.user["profile"]["calendarCheckedAt"], ACTIVE.isoformat())

    def test_provider_lookup_runs_without_delivery_lease_and_token_fences_same_address(self):
        now = ACTIVE + timedelta(hours=6)
        locked = []
        def acquire(user_id):
            self.assertFalse(locked)
            locked.append(user_id)
            return "lease"
        def release(user_id, token):
            self.assertEqual(locked.pop(), user_id)
        def lookup(user_id, profile, when):
            self.assertFalse(locked)
            self.store.user["profile"].pop("calendarAttemptToken")
            self.store.user["revision"] += 1
            return {"calendarCheckedAt": now.isoformat()}
        with patch.object(self.store, "try_acquire_delivery", side_effect=acquire), patch.object(
            self.store, "release_delivery", side_effect=release
        ), patch.object(self.app, "refresh_calendar", side_effect=lookup):
            self.app.tick(now, "provider")
        self.assertFalse(locked)
        self.assertEqual(self.store.user["profile"]["calendarCheckedAt"], ACTIVE.isoformat())

    def test_provider_result_is_discarded_after_lifecycle_change(self):
        now = ACTIVE + timedelta(hours=6)
        def lookup(user_id, profile, when):
            self.store.user.update({"disabled": True, "lifecycleAt": now.isoformat()})
            self.store.user["revision"] += 1
            return {"calendarCheckedAt": now.isoformat()}
        with patch.object(self.app, "refresh_calendar", side_effect=lookup):
            self.app.tick(now, "provider")
        self.assertEqual(self.store.user["profile"]["calendarCheckedAt"], ACTIVE.isoformat())

    def test_calendar_refresh_keeps_recent_past_but_discards_old_and_stale_future_rows(self):
        schedule = SimpleNamespace(prem_code="prem", pickups=(
            SimpleNamespace(date=service.date(2026, 12, 17), garbage=True,
                            recycling=False, food_yard=True, holiday_shift_days=None, holiday_name=None),
        ))
        old_rows = [
            {"date": "2026-12-03", "recycling": True},
            {"date": "2026-12-09", "garbage": False, "foodYard": True},
            {"date": "2026-10-01", "garbage": True},
            {"date": "2026-12-24", "garbage": True},
        ]
        result = service.calendar_fields(schedule, ACTIVE, old_rows)
        self.assertEqual(result["pickups"], [
            {"date": "2026-12-03", "garbage": True, "recycling": True, "foodYard": False},
            {"date": "2026-12-09", "garbage": False, "recycling": False, "foodYard": True},
            {"date": "2026-12-17", "garbage": True, "recycling": False, "foodYard": True},
        ])

    def test_calendar_fields_preserve_sanitized_provider_stream_names(self):
        schedule = SimpleNamespace(prem_code="prem", pickups=(), material_names={
            "trash": "Garbage", "recycling": "Blue\nCart", "foodYard": "Organics!",
        })
        result = service.calendar_fields(schedule, ACTIVE)
        self.assertEqual(result["materialNames"], {
            "trash": "Garbage", "recycling": "Blue Cart", "foodYard": "Organics",
        })

    def test_calendar_fields_bounds_provider_input_and_saved_horizon(self):
        today = ACTIVE.date()
        normal = service.seattle.Pickup(today, True, False)
        too_many = SimpleNamespace(pickups=(normal,) * (service.MAX_PROVIDER_PICKUPS + 1))
        with self.assertRaisesRegex(ValueError, "supported number of pickups"):
            service.calendar_fields(too_many, ACTIVE)
        schedule = SimpleNamespace(pickups=(
            normal,
            service.seattle.Pickup(today + timedelta(days=367), True, False),
            service.seattle.Pickup(today - timedelta(days=36), True, False),
        ))
        self.assertEqual([row["date"] for row in service.calendar_fields(schedule, ACTIVE)["pickups"]],
                         [today.isoformat()])

    def test_pickup_routine_uses_actual_local_pickup_day_and_existing_acknowledgement(self):
        self.assertEqual(self.app.pickup_routine(USER, FIRST, PICKUP_DAY),
                         "Don't forget to take out the trash and recycling!")
        self.assertEqual(self.app.pickup_routine(USER, SECOND, PICKUP_DAY),
                         "Don't forget to take out the trash and recycling!")
        self.assertEqual(self.store.user["profile"]["alertTime"], "07:30")
        self.assertNotIn("completedBy", self.store.user)

    def test_pickup_routine_is_silent_day_before_even_while_widget_is_active(self):
        yesterday = datetime.fromisoformat("2026-12-09T10:00:00-08:00")
        self.store.user["profile"]["pickups"][0]["date"] = "2026-12-10"
        self.assertEqual(service.widget_state(self.store.user, FIRST, yesterday)["status"], "active")
        self.assertIsNone(self.app.pickup_routine(USER, FIRST, yesterday))

    def test_pickup_routine_respects_free_device_and_paid_household_completion(self):
        self.app.mark_done(USER, FIRST, "2026-12-10", PICKUP_DAY)
        self.assertIsNone(self.app.pickup_routine(USER, FIRST, PICKUP_DAY))
        self.assertEqual(self.app.pickup_routine(USER, SECOND, PICKUP_DAY),
                         "Don't forget to take out the trash and recycling!")
        self.store.user["paidUntil"] = "2027-01-01T00:00:00+00:00"
        self.assertEqual(self.app.pickup_routine(USER, SECOND, PICKUP_DAY),
                         "Don't forget to take out the trash and recycling!")
        self.app.mark_done(USER, SECOND, "2026-12-10", PICKUP_DAY)
        self.assertIsNone(self.app.pickup_routine(USER, SECOND, PICKUP_DAY))

    def test_pickup_routine_expires_at_nine_on_actual_holiday_shifted_date(self):
        self.store.user["profile"]["pickups"] = [
            {"date": "2026-12-10", "recycling": False,
             "holidayShiftDays": 1, "holidayName": "Winter Holiday"}
        ]
        before_expiry = datetime.fromisoformat("2026-12-10T08:59:00-08:00")
        at_expiry = datetime.fromisoformat("2026-12-10T09:00:00-08:00")
        self.assertEqual(self.app.pickup_routine(USER, FIRST, before_expiry),
                         "Don't forget to take out the trash!")
        self.assertIsNone(self.app.pickup_routine(USER, FIRST, at_expiry))
        self.assertIsNone(self.app.pickup_routine(
            USER, FIRST, datetime.fromisoformat("2026-12-09T10:00:00-08:00")))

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

    def test_shared_completion_publishes_before_the_next_tick(self):
        self.app.self_hosted = True
        self.assertTrue(self.app.complete_and_publish(USER, SECOND, "2026-12-10", ACTIVE))

        devices, state = self.send.call_args.args
        self.assertEqual(devices, [SECOND, FIRST])
        self.assertEqual(state["status"], "completed")
        self.assertEqual(self.store.user["completedBy"], {"household": "2026-12-10", SECOND: "2026-12-10"})
        self.app.tick(ACTIVE)
        self.send.assert_called_once()

    def test_free_completion_only_publishes_to_tapped_device(self):
        self.assertTrue(self.app.complete_and_publish(USER, FIRST, "2026-12-10", ACTIVE))

        devices, state = self.send.call_args.args
        self.assertEqual(devices, [FIRST])
        self.assertEqual(state["status"], "completed")

    def test_saved_completion_survives_unavailable_push_and_can_retry(self):
        self.app.self_hosted = True
        self.send.side_effect = [OSError("Alexa unavailable"), {FIRST, SECOND}]
        self.assertTrue(self.app.complete_and_publish(USER, FIRST, "2026-12-10", ACTIVE))
        self.assertTrue(self.app.complete_and_publish(USER, FIRST, "2026-12-10", ACTIVE))

        self.assertEqual(self.send.call_count, 2)
        receipt = self.store.user["delivered"][SECOND].removeprefix(service.DELIVERY_RECEIPT_PREFIX)
        self.assertEqual(json.loads(receipt)["status"], "completed")
        self.assertFalse(self.app.complete_and_publish(USER, FIRST, "2026-12-03", ACTIVE))
        self.assertEqual(self.send.call_count, 2)

    def test_tap_waits_briefly_for_existing_delivery_then_publishes_done(self):
        self.app.self_hosted = True
        self.store.try_acquire_delivery = Mock(side_effect=[None, "test-delivery-lease"])
        with patch.object(service, "sleep") as wait:
            self.assertTrue(self.app.complete_and_publish(USER, FIRST, "2026-12-10", ACTIVE))

        wait.assert_called_once()
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[1]["status"], "completed")

    def test_refresh_uses_saved_completion_even_if_scan_saw_active(self):
        def acquire_after_tap(user_id):
            self.assertTrue(self.app.mark_done(user_id, FIRST, "2026-12-10", ACTIVE))
            return "test-delivery-lease"

        self.app.self_hosted = True
        self.store.try_acquire_delivery = acquire_after_tap
        self.app.tick(ACTIVE)

        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[1]["status"], "completed")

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
