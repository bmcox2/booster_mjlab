"""Stopping a reply part-way (barge-in, notes/plans/barge_in_plan.md).

One CancelToken per turn. Whoever decides to interrupt (the Enter key now, the barge-in detector later) calls
token.set(reason). Everything that must stop has either registered a callback with on_set (the Player fades out,
the gesture service gets /cancel) or checks token.is_set() in its own loop (the LLM stream, the TTS worker).
"""

from __future__ import annotations

import threading
import time
from typing import Callable


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[CancelToken], None]] = []
        self.reason: str | None = None
        self.at: float | None = None  # time.monotonic() of the first set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def set(self, reason: str = "cancel") -> bool:
        """Cancel (only the first call counts). Runs the callbacks on the calling thread. True if this call
        cancelled, False if it was already cancelled."""
        with self._lock:
            if self._event.is_set():
                return False
            self.reason, self.at = reason, time.monotonic()
            self._event.set()
            callbacks = list(self._callbacks)
        for fn in callbacks:
            _safe(fn, self)
        return True

    def on_set(self, fn: Callable[[CancelToken], None]) -> None:
        """Call fn(token) when the token is set (at once if it already is)."""
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(fn)
                return
        _safe(fn, self)


def _safe(fn, token) -> None:
    try:
        fn(token)
    except Exception as e:  # a failing listener must not stop the others (or the conversation)
        print(f"[cancel] {getattr(fn, '__name__', fn)} failed: {type(e).__name__}: {e}")
