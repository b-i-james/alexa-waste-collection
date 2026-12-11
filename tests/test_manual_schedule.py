import unittest
from datetime import date, datetime

from backend import manual_schedule


class ManualScheduleTests(unittest.TestCase):
    def test_normalize_and_group_independent_streams(self):
        rules = manual_schedule.normalize({
            "trash": {"first_date": "2026-12-03"},
            "recycling": {"first_date": "2026-12-03", "interval_weeks": 2},
            "food_yard": {"first_date": "2026-12-04", "interval_weeks": 2},
        }, date(2026, 12, 10))
        self.assertEqual(rules["trash"]["interval_weeks"], 1)
        schedule = manual_schedule.get_collections(rules, date(2026, 12, 10))
        rows = {p.date: p for p in schedule.pickups}
        self.assertTrue(rows[date(2026, 12, 3)].garbage)
        self.assertTrue(rows[date(2026, 12, 3)].recycling)
        self.assertFalse(rows[date(2026, 12, 10)].recycling)
        self.assertTrue(rows[date(2026, 12, 4)].food_yard)
        self.assertFalse(rows[date(2026, 12, 4)].garbage)
        self.assertEqual([p.date for p in schedule.pickups], sorted(rows))

    def test_window_history_future_and_first_date(self):
        rules = {"recycling": {"first_date": "2020-01-01", "interval_weeks": 2}}
        rows = manual_schedule.get_collections(rules, date(2026, 8, 31)).pickups
        self.assertGreaterEqual(rows[0].date, date(2026, 8, 1))
        self.assertLess(rows[0].date, date(2026, 8, 31))
        self.assertLessEqual(rows[-1].date, date(2027, 2, 28))
        self.assertGreater(rows[-1].date, date(2027, 2, 1))
        later = manual_schedule.get_collections({"trash": {"first_date": "2027-01-01"}}, date(2026, 12, 10))
        self.assertEqual(later.pickups[0].date, date(2027, 1, 1))

    def test_invalid_rules_are_rejected(self):
        cases = [{}, {"other": {}}, {"trash": None}, {"trash": {}},
                 {"trash": {"first_date": "2026-02-30"}},
                 {"trash": {"first_date": "2026-1-01"}},
                 {"trash": {"first_date": "2026-01-01", "interval_weeks": True}},
                 {"trash": {"first_date": "2026-01-01", "interval_weeks": 3}},
                 {"trash": {"first_date": "2026-01-01", "address": "secret"}}]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                manual_schedule.normalize(value, date(2026, 1, 1))
        with self.assertRaises(ValueError):
            manual_schedule.normalize({"trash": {"first_date": "2026-01-01"}}, datetime(2026, 1, 1))


if __name__ == "__main__":
    unittest.main()
