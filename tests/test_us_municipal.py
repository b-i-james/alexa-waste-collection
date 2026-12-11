import json
import unittest
from datetime import date
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from backend import us_municipal as municipal


class Response:
    status = 200

    def __init__(self, payload):
        self.body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, size=-1):
        return self.body[:size]


class MunicipalTests(unittest.TestCase):
    def test_only_two_reviewed_modules_are_enabled(self):
        self.assertTrue(municipal.supported("sanantonio_gov"))
        self.assertTrue(municipal.supported("talgov_com"))
        self.assertFalse(municipal.supported("nyc_gov"))
        self.assertFalse(municipal.supported("ics"))

    def test_san_antonio_merges_provider_days_without_guessing_holidays(self):
        fixture = [{"attributes": {
            "Garbage": "MONDAY", "Recycle": "MONDAY",
            "Organics": "WEDNESDAY", "isQualifyOrganics": True,
            "Brush": "Week of 12/14/2026", "Bulky": "Week of 12/21/2026",
        }}]
        seen = []

        def opener(request, timeout):
            seen.append((request, timeout))
            return Response(fixture)

        with patch.object(municipal, "_local_today", return_value=date(2026, 12, 9)):
            result = municipal.get_collections(
                "sanantonio_gov", {"address": "999 Synthetic Test Ave"}, "America/Chicago", opener=opener,
            )

        by_date = {pickup.date: pickup for pickup in result.pickups}
        self.assertTrue(by_date[date(2026, 12, 14)].garbage)
        self.assertTrue(by_date[date(2026, 12, 14)].recycling)
        self.assertFalse(by_date[date(2026, 12, 14)].food_yard)
        self.assertTrue(by_date[date(2026, 12, 9)].food_yard)
        self.assertEqual(result.material_names["garbage"], "Garbage")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], municipal.TIMEOUT_SECONDS)
        self.assertEqual(parse_qs(urlparse(seen[0][0].full_url).query)["addr"], ["999 Synthetic Test Ave"])

    def test_tallahassee_requires_an_exact_address_match_and_uses_provider_weekday(self):
        replies = [
            [{"address": "999 Synthetic Test Ave", "customernumber": "cust", "serviceid": "svc"}],
            [{"pickupmonday": "Yes"}],
        ]
        seen = []

        def opener(request, timeout):
            seen.append(request.full_url)
            return Response(replies.pop(0))

        with patch.object(municipal, "_local_today", return_value=date(2026, 12, 9)):
            result = municipal.get_collections(
                "talgov_com", {"address": "999 Synthetic Test Ave"}, "America/New_York", opener=opener,
            )

        self.assertEqual(result.pickups[0].date, date(2026, 12, 14))
        self.assertTrue(result.pickups[0].garbage)
        self.assertTrue(result.pickups[0].recycling)
        self.assertEqual(len(seen), 2)
        self.assertEqual(replies, [])

    def test_provider_failures_are_sanitized(self):
        def opener(request, timeout):
            raise OSError("private address and upstream body")

        with patch.object(municipal, "_local_today", return_value=date(2026, 12, 9)):
            with self.assertRaisesRegex(municipal.MunicipalProviderError, "returned invalid data") as raised:
                municipal.get_collections(
                    "sanantonio_gov", {"address": "Private Test Address"}, "America/Chicago", opener=opener,
                )
        self.assertNotIn("Private Test Address", str(raised.exception))
        self.assertNotIn("upstream body", str(raised.exception))

    def test_tallahassee_rejects_ambiguous_matches(self):
        payload = [
            {"address": "999 Synthetic Test Ave", "customernumber": "one", "serviceid": "svc"},
            {"address": "999 Synthetic Test Ave", "customernumber": "two", "serviceid": "svc"},
        ]
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return Response(payload)

        with patch.object(municipal, "_local_today", return_value=date(2026, 12, 9)):
            with self.assertRaises(municipal.MunicipalProviderError):
                municipal.get_collections(
                    "talgov_com", {"address": "999 Synthetic Test Ave"}, "America/New_York", opener=opener,
                )
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
