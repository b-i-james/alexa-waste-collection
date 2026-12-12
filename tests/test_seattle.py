import json
import unittest
from datetime import date
from unittest.mock import patch

from backend import seattle


def response(payload):
    return json.dumps(payload).encode()


def provider_responses():
    return [
        response({"address": [{"premCode": "synthetic-prem"}]}),
        response({"account": {"accountNumber": "synthetic-account"}}),
        response({"access_token": "synthetic-token"}),
        response({
            "accountSummaryType": {"swServices": [{"services": [
                {"description": "Garbage", "servicePointId": "g"},
                {"description": "Recycle", "servicePointId": "r"},
                {"description": "Food/Yard Waste", "servicePointId": "f"},
            ]}]},
            "accountContext": {"personId": "synthetic-person", "companyCd": "synthetic-company"},
        }),
        response({"calendar": {
            "g": ["11/05/2026", "11/12/2026", "11/19/2026", "11/27/2026", "12/03/2026"],
            "r": ["11/05/2026", "11/19/2026", "11/27/2026", "12/03/2026", "12/10/2026"],
            "f": ["11/05/2026", "12/17/2026"],
        }}),
    ]


class StubResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, size=-1):
        return self.body


class SeattleTests(unittest.TestCase):
    def test_unions_all_actual_service_dates_without_an_extra_request(self):
        bodies = provider_responses()
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return StubResponse(bodies.pop(0))

        result = seattle.get_collections("Synthetic Test Address", opener=opener)

        self.assertEqual(result.prem_code, "synthetic-prem")
        self.assertEqual([pickup.date for pickup in result.pickups], [
            date(2026, 11, 5), date(2026, 11, 12), date(2026, 11, 19),
            date(2026, 11, 27), date(2026, 12, 3), date(2026, 12, 10),
            date(2026, 12, 17),
        ])
        self.assertEqual([pickup.garbage for pickup in result.pickups], [True, True, True, True, True, False, False])
        self.assertEqual([pickup.recycling for pickup in result.pickups], [True, False, True, True, True, True, False])
        self.assertEqual([pickup.food_yard for pickup in result.pickups], [True, False, False, False, False, False, True])
        self.assertEqual(len(requests), 5)
        self.assertTrue(all(timeout > 0 for _, timeout in requests))
        self.assertEqual([request.full_url.rsplit("/", 1)[-1] for request, _ in requests], [
            "findaddress", "findAccount", "guest", "swsummary", "solidwastecalendar",
        ])
        self.assertNotIn("Synthetic Test Address", repr(result))
        self.assertEqual(bodies, [])

    def test_legacy_positional_pickup_constructor_keeps_holiday_fields(self):
        pickup = seattle.Pickup(date(2026, 1, 1), True, False, 1, "New Year’s Day")
        self.assertEqual(pickup.holiday_name, "New Year’s Day")
        self.assertFalse(pickup.food_yard)

    def test_attributes_thanksgiving_only_when_regular_weekday_is_confirmed(self):
        bodies = provider_responses()

        def opener(request, timeout):
            return StubResponse(bodies.pop(0))

        inferred = seattle.get_collections("Synthetic Test Address", opener=opener)
        moved = next(pickup for pickup in inferred.pickups if pickup.date == date(2026, 11, 27))
        self.assertEqual(moved.holiday_name, "Thanksgiving")
        self.assertEqual(moved.holiday_shift_days, 1)

        bodies = provider_responses()
        with patch.object(seattle, "_confirmed_weekday", return_value=None):
            unconfirmed = seattle.get_collections("Synthetic Test Address", opener=lambda request, timeout: StubResponse(bodies.pop(0)))
        ambiguous = next(pickup for pickup in unconfirmed.pickups if pickup.date == date(2026, 11, 27))
        self.assertIsNone(ambiguous.holiday_name)
        self.assertIsNone(ambiguous.holiday_shift_days)

    def test_attributes_christmas_and_new_year_only_on_verified_next_day(self):
        cases = [
            (date(2026, 12, 26), 4, (1, "Christmas")),
            (date(2027, 1, 2), 4, (1, "New Year’s Day")),
            (date(2026, 12, 26), 3, (None, None)),
            (date(2026, 12, 25), 4, (None, None)),
        ]
        for pickup_date, usual_weekday, expected in cases:
            with self.subTest(pickup_date=pickup_date, usual_weekday=usual_weekday):
                self.assertEqual(seattle._holiday_for_pickup(pickup_date, usual_weekday), expected)

    def test_rejects_raw_addresses_over_160_characters_before_provider_call(self):
        for address in ("x" * 161, " " * 160 + "x"):
            with self.subTest(address=address), patch.object(seattle, "_resolve_prem_code") as resolve:
                with self.assertRaisesRegex(seattle.SeattleProviderError, "Seattle collection service returned invalid data") as raised:
                    seattle.get_collections(address)
                resolve.assert_not_called()
                self.assertNotIn(address, str(raised.exception))

    def test_accepts_160_character_raw_address_and_trims_whitespace(self):
        bodies = provider_responses()
        requests = []

        def opener(request, timeout):
            requests.append(request)
            return StubResponse(bodies.pop(0))

        seattle.get_collections(" " + "x" * 158 + " ", opener=opener)
        self.assertEqual(json.loads(requests[0].data)["address"]["addressLine1"], "x" * 158)

    def test_rejects_ambiguous_address_before_fetching_a_calendar(self):
        reply = response({"address": [{"premCode": "one"}, {"premCode": "two"}]})
        calls = []
        def opener(request, timeout):
            calls.append(request)
            return StubResponse(reply)
        with self.assertRaises(seattle.SeattleProviderError):
            seattle.get_collections("Synthetic Test Address", opener=opener)
        self.assertEqual(len(calls), 1)

    def test_rejects_provider_shape_errors_without_echoing_provider_content(self):
        def opener(request, timeout):
            return StubResponse(b"private upstream response text")

        with self.assertRaisesRegex(seattle.SeattleProviderError, "Seattle collection service returned invalid data") as raised:
            seattle.get_collections("Synthetic Test Address", opener=opener)
        self.assertNotIn("private upstream", str(raised.exception))
        self.assertNotIn("Synthetic Test Address", str(raised.exception))

    def test_accepts_prem_code_without_address_lookup(self):
        bodies = provider_responses()[1:]
        calls = []

        def opener(request, timeout):
            calls.append(request.full_url)
            return StubResponse(bodies.pop(0))

        result = seattle.get_collections(prem_code="synthetic-prem", opener=opener)
        self.assertEqual(result.prem_code, "synthetic-prem")
        self.assertEqual(len(calls), 4)
        self.assertNotIn("findaddress", " ".join(calls))

    def test_rejects_malformed_prem_code_before_provider_calls(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return StubResponse(b"{}")

        for invalid in ("", "prem code", "prem/../../code", "x" * 65):
            with self.subTest(prem_code=invalid):
                with self.assertRaises(seattle.SeattleProviderError):
                    seattle.get_collections(prem_code=invalid, opener=opener)
        self.assertEqual(calls, [])

    def test_rejects_oversized_and_out_of_horizon_calendar_lists(self):
        def get_with_calendar(dates):
            bodies = provider_responses()
            calendar = json.loads(bodies[-1])
            calendar["calendar"]["g"] = dates
            bodies[-1] = response(calendar)

            def opener(request, timeout):
                return StubResponse(bodies.pop(0))

            return seattle.get_collections("Synthetic Test Address", opener=opener)

        too_many = [date.today().strftime("%m/%d/%Y")] * (seattle.MAX_CALENDAR_ROWS + 1)
        with self.assertRaises(seattle.SeattleProviderError):
            get_with_calendar(too_many)

        outside_horizon = (date.today() + seattle.timedelta(days=seattle.CALENDAR_FUTURE_DAYS + 1))
        with self.assertRaises(seattle.SeattleProviderError):
            get_with_calendar([outside_horizon.strftime("%m/%d/%Y")])

    def test_rejects_redirects_in_default_opener(self):
        handler = seattle._RejectRedirects()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "http://example.invalid"))
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://example.invalid"))


if __name__ == "__main__":
    unittest.main()
