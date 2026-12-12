import unittest
from datetime import date

from backend.rotation import MAX_NAME_LENGTH, MAX_ROSTER_SIZE, assignee, parse_roster


class ParseRosterTests(unittest.TestCase):
    def test_parses_trimmed_unicode_names_and_normalizes_unicode(self):
        self.assertEqual(parse_roster("  Zoë , 李雷, Jose\u0301  "), ("Zoë", "李雷", "José"))

    def test_empty_input_clears_roster(self):
        self.assertEqual(parse_roster(""), ())
        self.assertEqual(parse_roster("   "), ())

    def test_rejects_empty_entries(self):
        for raw in (",", "Alice,", ",Alice", "Alice, ,Bob"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_roster(raw)

    def test_rejects_duplicates_ignoring_case_and_unicode_normalization(self):
        for raw in ("Alice, alice", "José, Jose\u0301"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_roster(raw)

    def test_rejects_markup_and_control_characters(self):
        for raw in ("<b>Alice</b>", "Al\nice", "A\u200blice", "Alice\n"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_roster(raw)

    def test_enforces_roster_and_name_limits(self):
        with self.assertRaises(ValueError):
            parse_roster(",".join(f"Person{i}" for i in range(MAX_ROSTER_SIZE + 1)))
        with self.assertRaises(ValueError):
            parse_roster("A" * (MAX_NAME_LENGTH + 1))

    def test_rejects_non_text_input(self):
        with self.assertRaises(TypeError):
            parse_roster(None)


class AssigneeTests(unittest.TestCase):
    def test_rotation_uses_iso_monday_weeks_across_year_boundary(self):
        names = ("Alice", "Bob", "Casey")
        anchor = date(2024, 12, 30)  # Monday
        self.assertEqual(assignee(date(2024, 12, 30), anchor, names), "Alice")
        self.assertEqual(assignee(date(2025, 1, 5), anchor, names), "Alice")
        self.assertEqual(assignee(date(2025, 1, 6), anchor, names), "Bob")
        self.assertEqual(assignee(date(2025, 1, 13), anchor, names), "Casey")
        self.assertEqual(assignee(date(2025, 1, 20), anchor, names), "Alice")

    def test_week_before_anchor_rotates_backwards_modulo_roster(self):
        self.assertEqual(
            assignee(date(2024, 12, 23), date(2024, 12, 30), ("Alice", "Bob", "Casey")),
            "Casey",
        )

    def test_holiday_shift_recovers_usual_pickup_week_even_across_monday(self):
        names = ("Alice", "Bob")
        anchor = date(2025, 1, 6)
        usual = date(2025, 1, 6)
        shifted_to_previous_week = date(2025, 1, 5)
        self.assertEqual(assignee(usual, anchor, names), "Alice")
        self.assertEqual(
            assignee(shifted_to_previous_week, anchor, names, holiday_shift_days=-1),
            "Alice",
        )

    def test_empty_roster_has_no_assignee(self):
        self.assertIsNone(assignee(date(2025, 1, 1), date(2025, 1, 1), ()))

    def test_rejects_non_date_and_non_integer_shift(self):
        with self.assertRaises(TypeError):
            assignee("2025-01-01", date(2025, 1, 1), ("Alice",))
        with self.assertRaises(TypeError):
            assignee(date(2025, 1, 1), date(2025, 1, 1), ("Alice",), holiday_shift_days=True)


if __name__ == "__main__":
    unittest.main()
