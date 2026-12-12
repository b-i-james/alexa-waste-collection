import http.client
import socket
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request

from backend.http_response import read_bounded_response


class BoundedResponseTests(unittest.TestCase):
    def test_body_read_requests_one_byte_beyond_size_cap(self):
        response = Mock()
        response.read.return_value = b"abc"
        self.assertEqual(read_bounded_response(response, 2, 5), b"abc")
        response.read.assert_called_once_with(3)

    def test_deadline_shuts_down_blocked_transport_and_rejects_partial_body(self):
        transport = Mock()
        response = Mock()
        with (
            patch("backend.http_response._response_socket", return_value=transport),
            patch("backend.http_response.threading.Timer") as timer_class,
            patch("backend.http_response.time.monotonic", side_effect=[10.0, 10.0, 15.0]),
        ):
            def finish_interrupted_read(size):
                timer_class.call_args.args[1]()
                return b"partial"

            response.read.side_effect = finish_interrupted_read
            with self.assertRaises(TimeoutError):
                read_bounded_response(response, 100, 5)
        self.assertEqual(timer_class.call_args.args[0], 5.0)
        self.assertTrue(timer_class.return_value.daemon)
        transport.shutdown.assert_called_once_with(socket.SHUT_RDWR)
        timer_class.return_value.cancel.assert_called_once_with()
        timer_class.return_value.join.assert_called_once_with()


class HeaderDeadlineTests(unittest.TestCase):
    def test_body_uses_remaining_budget_after_headers(self):
        from backend.http_response import DeadlineHTTPSConnection

        response = Mock(spec=http.client.HTTPResponse)
        response.read.return_value = b"payload"
        connection = DeadlineHTTPSConnection("example.test", timeout=5)
        connection.sock = Mock()
        with (
            patch("backend.http_response._response_socket", return_value=connection.sock),
            patch("backend.http_response.threading.Timer") as timer_class,
            patch("backend.http_response.time.monotonic", side_effect=[10, 10, 13, 13, 13, 14]),
            patch.object(http.client.HTTPSConnection, "getresponse", return_value=response),
        ):
            self.assertIs(connection.getresponse(), response)
            self.assertEqual(read_bounded_response(response, 100, 5), b"payload")
        self.assertEqual([call.args[0] for call in timer_class.call_args_list], [5, 2])

    def test_header_deadline_interrupts_socket_and_rejects_partial_response(self):
        from backend.http_response import DeadlineHTTPSConnection

        connection = DeadlineHTTPSConnection("example.test", timeout=5)
        transport = Mock()
        connection.sock = transport
        with (
            patch("backend.http_response.threading.Timer") as timer_class,
            patch("backend.http_response.time.monotonic", side_effect=[10.0, 10.0, 15.0]),
            patch.object(http.client.HTTPSConnection, "getresponse") as getresponse,
        ):
            def complete_after_deadline():
                timer_class.call_args.args[1]()
                return Mock()

            getresponse.side_effect = complete_after_deadline
            with self.assertRaises(TimeoutError):
                connection.getresponse()
        transport.shutdown.assert_called_once_with(socket.SHUT_RDWR)
        timer_class.return_value.cancel.assert_called_once_with()
        timer_class.return_value.join.assert_called_once_with()

    def test_handler_uses_deadline_connection(self):
        from backend.http_response import DeadlineHTTPSConnection, DeadlineHTTPSHandler

        handler = DeadlineHTTPSHandler()
        request = Request("https://example.test/")
        with patch.object(handler, "do_open", return_value="response") as do_open:
            self.assertEqual(handler.https_open(request), "response")
        self.assertIs(do_open.call_args.args[0], DeadlineHTTPSConnection)
        self.assertIs(do_open.call_args.args[1], request)
        self.assertEqual(set(do_open.call_args.kwargs), {"context"})

    def test_header_error_cancels_watchdog(self):
        from backend.http_response import DeadlineHTTPSConnection

        connection = DeadlineHTTPSConnection("example.test", timeout=5)
        connection.sock = Mock()
        with (
            patch("backend.http_response.threading.Timer") as timer_class,
            patch.object(http.client.HTTPSConnection, "getresponse", side_effect=OSError("closed")),
        ):
            with self.assertRaises(OSError):
                connection.getresponse()
        timer_class.return_value.cancel.assert_called_once_with()
        timer_class.return_value.join.assert_called_once_with()


class ConnectDeadlineTests(unittest.TestCase):
    def test_tcp_attempts_and_response_share_one_budget(self):
        from backend.http_response import DeadlineHTTPSConnection

        connection = DeadlineHTTPSConnection("example.test", timeout=5)
        first = Mock()
        first.connect.side_effect = OSError("unavailable")
        second = Mock()
        family, kind = socket.AF_INET, socket.SOCK_STREAM
        addresses = [(family, kind, 0, "", ("192.0.2.1", 443)),
                     (family, kind, 0, "", ("192.0.2.2", 443))]
        with (
            patch("backend.http_response._resolve", return_value=addresses) as resolve,
            patch("backend.http_response.socket.socket", side_effect=[first, second]),
            patch("backend.http_response.time.monotonic", side_effect=[10, 11, 13, 14]),
        ):
            self.assertIs(connection._create_connection(("example.test", 443), 5, None), second)
        resolve.assert_called_once_with(("example.test", 443), 15)
        first.settimeout.assert_called_once_with(4)
        first.close.assert_called_once_with()
        self.assertEqual([call.args[0] for call in second.settimeout.call_args_list], [2, 1])

    def test_dns_wait_uses_the_remaining_budget_and_limits_pending_resolvers(self):
        from backend.http_response import _resolve

        with (
            patch("backend.http_response._DNS_SLOTS") as slots,
            patch("backend.http_response.Future") as future,
            patch("backend.http_response.threading.Thread") as thread,
            patch("backend.http_response.time.monotonic", return_value=12),
        ):
            future.return_value.result.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                _resolve(("example.test", 443), 15)
        slots.acquire.assert_called_once_with(blocking=False)
        future.return_value.result.assert_called_once_with(timeout=3)
        thread.return_value.start.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
