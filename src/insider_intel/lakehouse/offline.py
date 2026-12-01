"""Hard offline guarantee for local-only tools: block every Python socket connection."""

from __future__ import annotations

import contextlib
import socket
from collections.abc import Iterator
from typing import Any


class NetworkAttempted(RuntimeError):
    """Raised by the socket guard: this code path must never touch the network."""


@contextlib.contextmanager
def no_network_guard() -> Iterator[dict[str, int]]:
    """Block outbound socket connections made from Python for the duration."""
    stats = {"attempts": 0}
    orig_connect, orig_create = socket.socket.connect, socket.create_connection

    def refuse(*args: Any, **kwargs: Any) -> Any:
        stats["attempts"] += 1
        raise NetworkAttempted(f"network access attempted: {args[1:] or kwargs}")

    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]
    try:
        yield stats
    finally:
        socket.socket.connect = orig_connect  # type: ignore[method-assign]
        socket.create_connection = orig_create  # type: ignore[assignment]
