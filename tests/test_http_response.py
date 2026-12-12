import socket
import unittest
from unittest.mock import Mock, patch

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


if __name__ == "__main__":
    unittest.main()
