import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from backend import us_sources


class SourceTests(unittest.TestCase):
    def test_nyc_converts_and_merges_streams(self):
        data = {"RegularCollectionSchedule": "Monday, Wednesday", "RecyclingCollectionSchedule": "Wednesday", "OrganicsCollectionSchedule": "Monday"}
        with patch.object(us_sources, "_nyc_response", return_value=data):
            schedule = us_sources.get_collections("nyc_gov", {"address": "test"}, "America/New_York")
        self.assertEqual(len(schedule.pickups), 2)
        monday = next(p for p in schedule.pickups if p.date.weekday() == 0)
        wednesday = next(p for p in schedule.pickups if p.date.weekday() == 2)
        self.assertTrue(monday.garbage and monday.food_yard)
        self.assertTrue(wednesday.garbage and wednesday.recycling)
        self.assertEqual(schedule.material_names["foodYard"], "Composting")

    def test_unreviewed_sources_and_extra_parameters_are_rejected(self):
        self.assertFalse(us_sources.supported("ics"))
        for provider, values in [("ics", {"url": "http://127.0.0.1"}), ("nyc_gov", {"address": "test", "url": "http://127.0.0.1"})]:
            with self.assertRaises(us_sources.SourceError):
                us_sources.get_collections(provider, values, "UTC")

    def test_provider_error_does_not_expose_values(self):
        with patch.object(us_sources, "_nyc_response", side_effect=ValueError("secret address")):
            with self.assertRaises(us_sources.SourceError) as error:
                us_sources.get_collections("nyc_gov", {"address": "secret address"}, "UTC")
        self.assertNotIn("secret", str(error.exception))
        self.assertIsNone(error.exception.__cause__)

    def test_pittsburgh_merges_dated_streams(self):
        data = [{"next_pickup_date": "12-15-2026", "next_recycling_date": "12-15-2026", "next_yard_date": ""}]
        with patch.object(us_sources, "_json_response", return_value=data) as request:
            schedule = us_sources.get_collections("pgh_st", {"house_number": "12", "street_name": "Main Street", "zipcode": "15201"}, "America/New_York")
        self.assertEqual(schedule.pickups[0].date, date(2026, 12, 15))
        self.assertTrue(schedule.pickups[0].garbage and schedule.pickups[0].recycling)
        self.assertTrue(request.call_args.args[0].startswith("https://pgh.st/locate/"))

    def test_pittsburgh_rejects_path_injection(self):
        with patch.object(us_sources, "_json_response") as request:
            with self.assertRaises(us_sources.SourceError):
                us_sources.get_collections("pgh_st", {"house_number": "12", "street_name": "../secret", "zipcode": "15201"}, "UTC")
            request.assert_not_called()

    def test_address_validation_precedes_nyc_and_pittsburgh_requests(self):
        calls = []

        class TrackedAddress(str):
            def strip(self):
                calls.append(True)
                return super().strip()

        structured = MagicMock(spec=list)
        with patch.object(us_sources, "_json_response") as request:
            with self.assertRaises(us_sources.SourceError):
                us_sources.get_collections("nyc_gov", {"address": TrackedAddress(" " * 300 + "1 Main")}, "UTC")
            with self.assertRaises(us_sources.SourceError):
                us_sources.get_collections("pgh_st", {
                    "house_number": "12", "street_name": structured, "zipcode": "15201",
                }, "UTC")
            request.assert_not_called()
        self.assertEqual(calls, [])
        structured.__str__.assert_not_called()

    def test_redirect_handler_refuses_cross_host_redirect(self):
        self.assertIsNone(us_sources._NoRedirect().redirect_request(None, None, 302, "", {}, "http://127.0.0.1/"))

    def test_bad_weekday_fails_closed(self):
        data = {"RegularCollectionSchedule": "holiday", "RecyclingCollectionSchedule": None, "OrganicsCollectionSchedule": None}
        with patch.object(us_sources, "_nyc_response", return_value=data):
            with self.assertRaises(us_sources.SourceError):
                us_sources.get_collections("nyc_gov", {"address": "test"}, "UTC")
