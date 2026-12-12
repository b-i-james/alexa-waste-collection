"""Bounded reads for municipal provider HTTP responses."""
from __future__ import annotations

import http.client
from contextlib import contextmanager
import socket
import threading
import time
from urllib.request import HTTPSHandler


def _response_socket(response):
    if not isinstance(response, http.client.HTTPResponse):
        return None
    fp = response.fp
    raw = getattr(fp, "raw", fp)
    return getattr(raw, "_sock", None)


@contextmanager
def _interrupt_at(transport, deadline: float, phase: str):
    def interrupt_read():
        try:
            transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # A response that has already closed has no read to interrupt.

    # Inactivity timeouts restart on each byte; interrupt the underlying socket
    # to bound even http.client's internal status and chunk-header parsing.
    timer = None
    if transport is not None:
        timer = threading.Timer(max(0, deadline - time.monotonic()), interrupt_read)
        timer.daemon = True
        timer.start()
    try:
        yield
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        if time.monotonic() >= deadline:
            raise TimeoutError(f"provider response {phase} deadline exceeded") from None


class DeadlineHTTPSConnection(http.client.HTTPSConnection):
    def getresponse(self):
        # Capture the connected TLS socket before getresponse can clear it.
        deadline = time.monotonic() + self.timeout
        with _interrupt_at(self.sock, deadline, "header"):
            response = super().getresponse()
        response._provider_read_deadline = deadline
        return response


class DeadlineHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(DeadlineHTTPSConnection, req, context=self._context)


def read_bounded_response(response, max_bytes: int, timeout_seconds: float) -> bytes:
    """Read up to the size cap plus one byte before the response deadline."""
    deadline = time.monotonic() + timeout_seconds
    if isinstance(response, http.client.HTTPResponse):
        deadline = min(deadline, getattr(response, "_provider_read_deadline", deadline))
    with _interrupt_at(_response_socket(response), deadline, "body"):
        return response.read(max_bytes + 1)
