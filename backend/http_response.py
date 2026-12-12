"""Bounded HTTP response reads with a total body deadline."""
from __future__ import annotations

import http.client
import time


_READ_CHUNK_BYTES = 64 * 1024


def _response_socket(response):
    """Return urllib's underlying socket when the response exposes one."""
    fp = getattr(response, "fp", None)
    raw = getattr(fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is None:
        sock = getattr(fp, "_sock", None)
    return sock if callable(getattr(sock, "settimeout", None)) else None


def read_bounded_response(response, max_bytes: int, timeout_seconds: float) -> bytes:
    """Read at most ``max_bytes + 1`` bytes before a monotonic deadline.

    urllib's HTTPResponse.read1() is incremental, including for chunked bodies.
    Before each transport read, tighten the socket timeout to the remaining
    total deadline. The single-read fallback keeps lightweight response fakes
    and compatible response implementations usable; urllib production
    responses take the deadline-enforced read1 path.
    """
    deadline = time.monotonic() + timeout_seconds
    # Restrict the incremental transport path to urllib's concrete response
    # type. Generic mocks often synthesize arbitrary attributes such as
    # ``read1`` and ``fp.raw._sock`` without implementing their behavior.
    read1 = getattr(response, "read1", None) if isinstance(response, http.client.HTTPResponse) else None
    sock = _response_socket(response) if callable(read1) else None
    if sock is None:
        body = response.read(max_bytes + 1)
        if time.monotonic() >= deadline:
            raise TimeoutError("provider response body deadline exceeded")
        return body

    chunks = []
    total = 0
    while total <= max_bytes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("provider response body deadline exceeded")
        sock.settimeout(remaining)
        chunk = read1(min(_READ_CHUNK_BYTES, max_bytes + 1 - total))
        if time.monotonic() >= deadline:
            raise TimeoutError("provider response body deadline exceeded")
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)
