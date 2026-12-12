import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

from backend.reminders import Pickup, format_widget_state, get_policy, pickup_expired, reminder_due_at


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.zone = ZoneInfo("America/Los_Angeles")
        self.pickup = Pickup(date(2026, 4, 8), recycling=True)

    def test_free_tier_uses_nine_am_one_calendar_day_before(self):
        result = reminder_due_at(
            self.pickup, datetime(2026, 4, 1, 0, tzinfo=ZoneInfo("UTC")),
            "America/Los_Angeles", tier="free",
        )
        self.assertEqual(result, datetime(2026, 4, 7, 9, tzinfo=self.zone))

    def test_paid_tier_uses_custom_local_time_and_calendar_offset(self):
        result = reminder_due_at(
            self.pickup, datetime(2026, 4, 1, tzinfo=ZoneInfo("UTC")),
            "America/Los_Angeles", tier="paid", custom_time="07:35", days_before=2,
        )
        self.assertEqual(result, datetime(2026, 4, 6, 7, 35, tzinfo=self.zone))

    def test_calendar_arithmetic_is_dst_safe(self):
        pickup = Pickup(date(2026, 3, 9))
        result = reminder_due_at(
            pickup, datetime(2026, 3, 1, tzinfo=ZoneInfo("UTC")),
            "America/Los_Angeles", tier="paid", custom_time="08:15", days_before=2,
        )
        self.assertEqual(result, datetime(2026, 3, 7, 8, 15, tzinfo=self.zone))
        self.assertEqual(result.utcoffset().total_seconds(), -8 * 3600)

    def test_due_time_is_inclusive_and_past_due_has_no_late_alert(self):
        due = datetime(2026, 4, 7, 9, tzinfo=self.zone)
        self.assertEqual(reminder_due_at(
            self.pickup, due, self.zone, tier="free"
        ), due)
        self.assertIsNone(reminder_due_at(
            self.pickup, datetime(2026, 4, 7, 9, 0, 1, tzinfo=self.zone),
            self.zone, tier="free",
        ))

    def test_no_alert_at_or_after_pickup_day_nine(self):
        for hour, minute in ((9, 0), (12, 0)):
            with self.subTest(hour=hour):
                self.assertIsNone(reminder_due_at(
                    self.pickup, datetime(2026, 4, 8, hour, minute, tzinfo=self.zone),
                    self.zone, tier="paid", custom_time="07:00", days_before=1,
                ))

    def test_free_and_paid_choices_are_explicit_and_self_hosted_gets_paid_features(self):
        free = get_policy("free")
        paid = get_policy("paid")
        self_hosted = get_policy("free", self_hosted=True)
        self.assertEqual((free.reminder_time, free.days_before, free.shared_completion), ("09:00", (1,), False))
        self.assertTrue(paid.shared_completion)
        self.assertEqual(paid.days_before, (1, 2, 3))
        self.assertEqual(self_hosted, paid)

    def test_free_tier_ignores_custom_paid_schedule(self):
        result = reminder_due_at(
            self.pickup, datetime(2026, 4, 1, tzinfo=ZoneInfo("UTC")),
            self.zone, tier="free", custom_time="06:20", days_before=3,
        )
        self.assertEqual(result, datetime(2026, 4, 7, 9, tzinfo=self.zone))

    def test_rejects_invalid_paid_time_and_offset(self):
        with self.assertRaises(ValueError):
            reminder_due_at(self.pickup, datetime(2026, 4, 1, tzinfo=ZoneInfo("UTC")), self.zone,
                            tier="paid", custom_time="25:70")
        with self.assertRaises(ValueError):
            reminder_due_at(self.pickup, datetime(2026, 4, 1, tzinfo=ZoneInfo("UTC")), self.zone,
                            tier="paid", custom_time="09:00", days_before=4)


class WidgetStateTests(unittest.TestCase):
    def setUp(self):
        self.zone = ZoneInfo("America/Los_Angeles")
        self.pickup = Pickup(date(2026, 4, 8), recycling=True, holiday_shift_days=2, holiday_name="Spring Holiday")

    def test_active_widget_has_exact_text_and_explicit_late_holiday_shift(self):
        state = format_widget_state(
            self.pickup, now=datetime(2026, 4, 7, 9, tzinfo=self.zone), timezone=self.zone, tier="free",
        )
        self.assertEqual(state, {
            "status": "active", "recycling": True, "garbage": True, "foodYard": False, "pickupId": "2026-04-08",
            "nextPickupText": "Next trash and recycling pickup is Wednesday, April 8",
            "pickupDateText": "Wednesday, April 8",
            "pickupWeekdayText": "Wednesday",
            "pickupMonthDayText": "April 8",
            "pickupRelativeText": "Tomorrow",
            "holidayText": "Pickup is 2 days late because of Spring Holiday",
            "binStages": {"trash": "open", "recycling": "open"},
            "pickupScopeText": "Next trash and recycling pickup",
            "pickupActionText": "Take out the trash and recycling",
            "pickupDoneText": "Done taking out trash and recycling",
        })

    def test_plural_and_early_shift_use_the_given_verified_provider_value(self):
        pickup = Pickup(date(2026, 4, 8), recycling=False, holiday_shift_days=-1)
        state = format_widget_state(
            pickup, now=datetime(2026, 4, 7, 9, tzinfo=self.zone), timezone=self.zone, tier="free",
        )
        self.assertEqual(state["nextPickupText"], "Next trash pickup is Wednesday, April 8")
        self.assertEqual(state["holidayText"], "Pickup is 1 day early because of the holiday")

    def test_provider_names_change_text_but_keep_due_stream_ids_canonical(self):
        pickup = Pickup(date(2026, 4, 8), garbage=True, recycling=False, food_yard=True)
        state = format_widget_state(
            pickup, now=datetime(2026, 4, 7, 9, tzinfo=self.zone), timezone=self.zone,
            tier="free", material_names={
                "trash": "Garbage & refuse", "recycling": "Blue cart",
                "foodYard": "Organics / yard debris",
            },
        )
        self.assertEqual(state["binStages"], {"trash": "open", "foodYard": "open"})
        self.assertEqual(state["pickupScopeText"], "Next Garbage & refuse and Organics / yard debris pickup")
        self.assertEqual(state["pickupActionText"], "Take out Garbage & refuse and Organics / yard debris")
        self.assertEqual(state["pickupDoneText"], "Done taking out Garbage & refuse and Organics / yard debris")
        self.assertEqual(state["binNameLabels"], {
            "trash": "Garbage & refuse", "foodYard": "Organics / yard debris",
        })
        self.assertNotIn("recycling", state["binNameLabels"])

    def test_provider_names_are_sanitized_and_garbage_only_has_no_other_stream(self):
        state = format_widget_state(
            Pickup(date(2026, 4, 8), garbage=True, recycling=False, food_yard=False),
            now=datetime(2026, 4, 7, 9, tzinfo=self.zone), timezone=self.zone, tier="free",
            material_names={"trash": " <script>General\nWaste!</script> ", "unknown": "Private"},
        )
        self.assertEqual(state["binStages"], {"trash": "open"})
        self.assertEqual(state["pickupScopeText"], "Next General Waste pickup")
        self.assertEqual(state["binNameLabels"], {"trash": "General Waste"})

    def test_zero_shift_has_no_holiday_text(self):
        pickup = Pickup(date(2026, 4, 8), holiday_shift_days=0, holiday_name="Spring Holiday")
        state = format_widget_state(
            pickup, now=datetime(2026, 4, 7, 9, tzinfo=self.zone), timezone=self.zone, tier="free",
        )
        self.assertIsNone(state["holidayText"])

    def test_free_widget_is_idle_until_activation_then_expires_at_nine(self):
        before = format_widget_state(
            self.pickup, now=datetime(2026, 4, 7, 8, 59, tzinfo=self.zone), timezone=self.zone, tier="free",
        )
        self.assertEqual(before["status"], "idle")
        self.assertEqual(before["pickupId"], "2026-04-08")
        at_expiry = datetime(2026, 4, 8, 9, tzinfo=self.zone)
        self.assertTrue(pickup_expired(self.pickup, at_expiry, self.zone))
        expired = format_widget_state(self.pickup, now=at_expiry, timezone=self.zone, tier="free")
        self.assertEqual(expired, {
            "status": "idle", "recycling": False, "garbage": False, "foodYard": False, "pickupId": None,
            "nextPickupText": None, "pickupDateText": None, "holidayText": None,
            "binStages": {},
            "pickupScopeText": None, "pickupActionText": None, "pickupDoneText": None,
        })

    def test_completion_requires_matching_pickup_id_and_active_window(self):
        args = dict(now=datetime(2026, 4, 7, 10, tzinfo=self.zone), timezone=self.zone, tier="free")
        stale = format_widget_state(self.pickup, completed_pickup_id="2026-04-01", **args)
        done = format_widget_state(self.pickup, completed_pickup_id="2026-04-08", **args)
        self.assertEqual(stale["status"], "active")
        self.assertEqual(done["status"], "completed")

    def test_relative_text_uses_seattle_midnight_and_keeps_the_actual_date(self):
        args = dict(timezone=self.zone, tier="free")
        earlier = format_widget_state(self.pickup, now=datetime(2026, 4, 6, 8, tzinfo=self.zone), **args)
        before_midnight = format_widget_state(self.pickup, now=datetime(2026, 4, 7, 23, 59, tzinfo=self.zone), **args)
        midnight = format_widget_state(self.pickup, now=datetime(2026, 4, 8, tzinfo=self.zone), **args)
        self.assertNotIn("pickupRelativeText", earlier)
        self.assertEqual(before_midnight["pickupRelativeText"], "Tomorrow")
        self.assertEqual(midnight["pickupRelativeText"], "Today")
        for state in (earlier, before_midnight, midnight):
            self.assertEqual(state["pickupDateText"], "Wednesday, April 8")

    def test_paid_custom_window_controls_active_transition(self):
        args = dict(timezone=self.zone, tier="paid", custom_time="18:30", days_before=3)
        before = format_widget_state(self.pickup, now=datetime(2026, 4, 5, 18, 29, tzinfo=self.zone), **args)
        active = format_widget_state(self.pickup, now=datetime(2026, 4, 5, 18, 30, tzinfo=self.zone), **args)
        self.assertEqual(before["status"], "idle")
        self.assertEqual(active["status"], "active")

    def test_material_stages_follow_prior_pickup_cutoff_and_alert_activation(self):
        pickup = Pickup(date(2026, 4, 15), garbage=True, recycling=True, food_yard=False)
        prior = [Pickup(date(2026, 4, 8), garbage=True, recycling=False)]
        args = dict(pickup=pickup, timezone=self.zone, tier="free", previous_pickups=prior)
        before_half = format_widget_state(now=datetime(2026, 4, 11, 20, 59, tzinfo=self.zone), **args)
        at_half = format_widget_state(now=datetime(2026, 4, 11, 21, tzinfo=self.zone), **args)
        before_activation = format_widget_state(now=datetime(2026, 4, 14, 8, 59, tzinfo=self.zone), **args)
        at_activation = format_widget_state(now=datetime(2026, 4, 14, 9, tzinfo=self.zone), **args)
        self.assertEqual(before_half["binStages"], {"trash": "closed", "recycling": "closed"})
        self.assertEqual(at_half["binStages"], {"trash": "peeking", "recycling": "closed"})
        self.assertEqual(before_activation["binStages"], {"trash": "peeking", "recycling": "closed"})
        self.assertEqual(at_activation["binStages"], {"trash": "open", "recycling": "open"})
        self.assertEqual(at_activation["pickupScopeText"], "Next trash and recycling pickup")
        self.assertEqual(at_activation["pickupActionText"], "Take out the trash and recycling")

    def test_biweekly_bin_opens_at_ninety_percent_before_alert_activation(self):
        args = {
            "pickup": Pickup(date(2026, 4, 15), recycling=True, garbage=False),
            "previous_pickups": [Pickup(date(2026, 4, 1), recycling=True, garbage=False)],
            "timezone": self.zone, "tier": "free",
        }
        before = format_widget_state(now=datetime(2026, 4, 13, 23, 23, tzinfo=self.zone), **args)
        after = format_widget_state(now=datetime(2026, 4, 13, 23, 24, tzinfo=self.zone), **args)
        self.assertEqual(before["binStages"], {"recycling": "peeking"})
        self.assertEqual(after["binStages"], {"recycling": "open"})
        self.assertEqual(after["status"], "idle")

    def test_unknown_previous_material_date_stays_closed_until_activation(self):
        pickup = Pickup(date(2026, 4, 15), garbage=False, food_yard=True)
        state = format_widget_state(
            pickup, now=datetime(2026, 4, 13, 12, tzinfo=self.zone), timezone=self.zone,
            tier="paid", custom_time="18:30", days_before=2,
        )
        self.assertEqual(state["binStages"], {"foodYard": "closed"})
        active = format_widget_state(
            pickup, now=datetime(2026, 4, 13, 18, 30, tzinfo=self.zone), timezone=self.zone,
            tier="paid", custom_time="18:30", days_before=2,
        )
        self.assertEqual(active["binStages"]["foodYard"], "open")
        self.assertEqual(active["pickupActionText"], "Take out food and yard waste")

    def test_missing_pickup_returns_empty_idle_payload(self):
        state = format_widget_state(None, now=datetime(2026, 4, 7, 9, tzinfo=self.zone), timezone=self.zone, tier="free")
        self.assertEqual(state, {
            "status": "idle", "recycling": False, "garbage": False, "foodYard": False, "pickupId": None,
            "nextPickupText": None, "pickupDateText": None, "holidayText": None,
            "binStages": {},
            "pickupScopeText": None, "pickupActionText": None, "pickupDoneText": None,
        })


if __name__ == "__main__":
    unittest.main()
