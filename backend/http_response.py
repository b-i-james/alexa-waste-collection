"""Bounded reads for municipal provider HTTP responses."""
from __future__ import annotations

import http.client
from concurrent.futures import Future
from contextlib import contextmanager
import socket
import threading
import time
from urllib.request import HTTPSHandler


_DNS_SLOTS = threading.BoundedSemaphore(4)


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("provider request deadline exceeded")
    return remaining


def _resolve(address, deadline):
    # System DNS may outlive the caller's timeout. Bound the workers and
    # avoid queuing more DNS lookups while those workers are still active.
    if not _DNS_SLOTS.acquire(blocking=False):
        raise TimeoutError("provider DNS resolver is busy")
    result = Future()

    def resolve():
        try:
            result.set_result(socket.getaddrinfo(*address, type=socket.SOCK_STREAM))
        except Exception as error:
            result.set_exception(error)
        finally:
            _DNS_SLOTS.release()

    try:
        threading.Thread(target=resolve, daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise
    return result.result(timeout=_remaining(deadline))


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
        timer = threading.Timer(_remaining(deadline), interrupt_read)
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
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = self._connect_socket
        self._provider_deadline = None

    def _deadline(self):
        if self._provider_deadline is None:
            timeout = self.timeout if isinstance(self.timeout, (int, float)) else 5
            self._provider_deadline = time.monotonic() + timeout
        return self._provider_deadline

    def _connect_socket(self, address, _timeout, source_address):
        deadline = self._deadline()
        addresses = _resolve(address, deadline)
        error = OSError("provider DNS returned no usable address")
        for family, kind, protocol, _, sockaddr in addresses:
            timeout = _remaining(deadline)
            transport = None
            try:
                transport = socket.socket(family, kind, protocol)
                transport.settimeout(timeout)
                if source_address:
                    transport.bind(source_address)
                transport.connect(sockaddr)
                transport.settimeout(_remaining(deadline))
                return transport
            except OSError as failure:
                error = failure
                if transport is not None:
                    transport.close()
        raise error

    def _tunnel(self):
        deadline = self._deadline()
        with _interrupt_at(self.sock, deadline, "proxy"):
            super()._tunnel()
        self.sock.settimeout(_remaining(deadline))

    def connect(self):
        try:
            super().connect()
            self.sock.settimeout(_remaining(self._deadline()))
        except OSError:
            self.close()
            raise

    def getresponse(self):
        # Capture the connected TLS socket before getresponse can clear it.
        deadline = self._deadline()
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
