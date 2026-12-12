"""Bounded reads for municipal provider HTTP responses."""
from __future__ import annotations

import http.client
import socket
import threading
import time


def _response_socket(response):
    if not isinstance(response, http.client.HTTPResponse):
        return None
    fp = response.fp
    raw = getattr(fp, "raw", fp)
    return getattr(raw, "_sock", None)


def read_bounded_response(response, max_bytes: int, timeout_seconds: float) -> bytes:
    """Read up to the size cap plus one byte within the response-body budget."""
    deadline = time.monotonic() + timeout_seconds
    transport = _response_socket(response)

    def interrupt_read():
        try:
            transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # A response that has already closed has no read to interrupt.

    # A socket inactivity timeout can be reset by each incoming byte, even
    # within http.client's parsing of a chunk header. Interrupt the transport
    # at the deadline so the read cannot wait for another byte afterward.
    timer = None
    if transport is not None:
        timer = threading.Timer(max(0, deadline - time.monotonic()), interrupt_read)
        timer.daemon = True
        timer.start()
    try:
        body = response.read(max_bytes + 1)
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        if time.monotonic() >= deadline:
            raise TimeoutError("provider response body deadline exceeded") from None
    return body
