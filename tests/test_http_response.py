import unittest
import http.client
from unittest.mock import patch

from backend.http_response import read_bounded_response


class FakeSocket:
    def __init__(self):
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)


class FakeHTTPResponse(http.client.HTTPResponse):
    def __init__(self, clock, chunks):
        self.clock = clock
        self.chunks = list(chunks)
        self.socket = FakeSocket()
        self.fp = type("File", (), {})()
        self.fp.raw = type("Raw", (), {"_sock": self.socket})()

    def read1(self, size):
        self.clock[0] += 1
        return self.chunks.pop(0) if self.chunks else b""


class BoundedResponseTests(unittest.TestCase):
    def test_incremental_reads_use_remaining_deadline(self):
        clock = [10.0]
        response = FakeHTTPResponse(clock, [b"abc", b"def"])
        with patch("backend.http_response.time.monotonic", side_effect=lambda: clock[0]):
            body = read_bounded_response(response, 100, 5)
        self.assertEqual(body, b"abcdef")
        self.assertEqual(response.socket.timeouts, [5.0, 4.0, 3.0])

    def test_expired_deadline_stops_body_read(self):
        clock = [10.0]
        response = FakeHTTPResponse(clock, [b"normal response"])
        with patch("backend.http_response.time.monotonic", side_effect=lambda: clock[0]):
            with self.assertRaises(TimeoutError):
                read_bounded_response(response, 100, 1)


if __name__ == "__main__":
    unittest.main()
