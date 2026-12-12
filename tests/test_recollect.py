import unittest
from importlib.util import find_spec
from unittest.mock import MagicMock, patch

from backend import recollect


PLACE = "00000000-0000-0000-0000-000000000000"
CLIENT = "11111111-1111-1111-1111-111111111111"
BASE = f"https://recollect-us.global.ssl.fastly.net/api/places/{PLACE}/services/123/events.en-US.ics"


class RecollectBoundaryTests(unittest.TestCase):
    def test_documented_hosts_and_optional_client_id(self):
        self.assertEqual(recollect._canonical_url(BASE + "?client_id=" + CLIENT), BASE)
        other = BASE.replace("recollect-us.global.ssl.fastly.net", "recollect.a.ssl.fastly.net").replace("en-US.ics", "en.ics")
        self.assertEqual(recollect._canonical_url(other), other)

    def test_rejects_untrusted_or_ambiguous_urls(self):
        values = [BASE.replace("https:", "http:"), BASE.replace("https:", "webcal:"),
                  BASE.replace("recollect-us.global.ssl.fastly.net", "recollect-us.global.ssl.fastly.net.evil.test"),
                  BASE.replace("https://", "https://user@"), BASE.replace(".net/", ".net:443/"),
                  BASE.replace("/api/", "/api/%2e%2e/"), BASE + "#fragment", BASE + "?x=1",
                  BASE + "?client_id=" + CLIENT + "&url=http://127.0.0.1", BASE + "\n"]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                recollect._canonical_url(value)

    def test_fetch_strips_client_id_and_bounds_body(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(recollect, "build_opener", return_value=opener):
            self.assertTrue(recollect.fetch_feed(BASE + "?client_id=" + CLIENT).startswith(b"BEGIN"))
        self.assertEqual(opener.open.call_args.args[0].full_url, BASE)
        response.__enter__.return_value.read.assert_called_once_with(recollect._MAX_BYTES + 1)
        response.__enter__.return_value.read.return_value = b"x" * (recollect._MAX_BYTES + 1)
        with patch.object(recollect, "build_opener", return_value=opener), self.assertRaises(recollect.RecollectError):
            recollect.fetch_feed(BASE)

    def test_redirects_are_never_followed(self):
        self.assertIsNone(recollect._NoRedirect().redirect_request(None, None, 302, "", {}, "http://127.0.0.1"))

    def test_errors_do_not_disclose_url(self):
        with patch.object(recollect, "build_opener", side_effect=RuntimeError(BASE)):
            with self.assertRaises(recollect.RecollectError) as error:
                recollect.fetch_feed(BASE)
        self.assertNotIn(PLACE, str(error.exception))
        self.assertIsNone(error.exception.__cause__)


@unittest.skipUnless(find_spec("icalendar"), "Install requirements-us-pilot.txt for ReCollect parser tests")
class RecollectParserTests(unittest.TestCase):
    def calendar(self, content):
        return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + content + "END:VCALENDAR\r\n").encode()

    def test_single_and_weekly_events_merge(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("UTC")).date()
        start = today.strftime("%Y%m%d")
        content = (f"BEGIN:VEVENT\r\nUID:one\r\nDTSTART;VALUE=DATE:{start}\r\nSUMMARY:Trash and Recycling\r\nEND:VEVENT\r\n"
                   f"BEGIN:VEVENT\r\nUID:two\r\nDTSTART;VALUE=DATE:{start}\r\nSUMMARY:Organics\r\nRRULE:FREQ=WEEKLY;COUNT=2\r\nEND:VEVENT\r\n")
        with patch.object(recollect, "fetch_feed", return_value=self.calendar(content)):
            result = recollect.get_collections({"url": BASE}, "UTC")
        self.assertEqual(len(result.pickups), 2)
        self.assertTrue(result.pickups[0].garbage and result.pickups[0].recycling and result.pickups[0].food_yard)
        self.assertEqual(result.pickups[1].date, today + timedelta(days=7))

    def test_material_parser_preserves_supported_combinations(self):
        self.assertEqual(recollect._material_parts("trash and recycling"), ["trash", "recycling"])
        self.assertEqual(recollect._material_parts("trash, and recycling"), ["trash", "recycling"])
        self.assertEqual(recollect._material_parts("trash   and\torganics"), ["trash", "organics"])
        self.assertEqual(recollect._material_parts("food and yard waste"), ["food", "yard waste"])

    def test_overlong_summary_is_rejected(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        day = datetime.now(ZoneInfo("UTC")).strftime("%Y%m%d")
        summary = "x" * (recollect._MAX_SUMMARY_CHARS + 1)
        content = (f"BEGIN:VEVENT\r\nUID:one\r\nDTSTART;VALUE=DATE:{day}\r\n"
                   f"SUMMARY:{summary}\r\nEND:VEVENT\r\n")
        with patch.object(recollect, "fetch_feed", return_value=self.calendar(content)):
            with self.assertRaises(recollect.RecollectError):
                recollect.get_collections({"url": BASE}, "UTC")

    def test_rejects_unsupported_exceptions_and_recurrence(self):
        for extra in ("RRULE:FREQ=MONTHLY\r\n", "RRULE:FREQ=WEEKLY;BYDAY=MO\r\n", "EXDATE;VALUE=DATE:20261214\r\n"):
            content = "BEGIN:VEVENT\r\nUID:one\r\nDTSTART;VALUE=DATE:20261211\r\nSUMMARY:Trash\r\n" + extra + "END:VEVENT\r\n"
            with self.subTest(extra=extra), patch.object(recollect, "fetch_feed", return_value=self.calendar(content)):
                with self.assertRaises(recollect.RecollectError):
                    recollect.get_collections({"url": BASE}, "UTC")

    def test_metadata_does_not_trigger_secondary_fetch(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        day = datetime.now(ZoneInfo("UTC")).strftime("%Y%m%d")
        content = (f"BEGIN:VEVENT\r\nUID:one\r\nDTSTART;VALUE=DATE:{day}\r\nSUMMARY:Trash\r\n"
                   "ATTACH:http://127.0.0.1/private\r\nURL:http://127.0.0.1/private\r\nEND:VEVENT\r\n")
        with patch.object(recollect, "fetch_feed", return_value=self.calendar(content)) as fetch, patch.object(recollect, "build_opener") as opener:
            result = recollect.get_collections({"url": BASE}, "UTC")
        self.assertEqual(len(result.pickups), 1)
        fetch.assert_called_once()
        opener.assert_not_called()
