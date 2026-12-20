"""One write lock and one debounced pusher for the file this process owns.

Streamlit runs every browser session in one process, so a single lock serialises writes.
Decisions are pushed at once; other writes are pushed at most every DELAY_SECONDS.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

WRITE_LOCK = threading.RLock()
DELAY_SECONDS = 10.0


class Pusher:
    def __init__(self, push: Callable[[], object], clock: Callable[[], float] = time.monotonic) -> None:
        self._push = push
        self._clock = clock
        self._due_at: float | None = None
        self.last_error: str | None = None

    @property
    def unsynced(self) -> bool:
        """True while a write has not reached the data repo."""
        return self._due_at is not None

    def request(self, *, urgent: bool = False) -> None:
        """Ask for a push: now if urgent, otherwise within DELAY_SECONDS."""
        if urgent:
            self._due_at = self._clock()
            self.tick()
        elif self._due_at is None:
            self._due_at = self._clock() + DELAY_SECONDS

    def tick(self) -> bool:
        """Push if one is due. A failed push stays due and is retried on the next tick."""
        if self._due_at is None or self._clock() < self._due_at:
            return False
        try:
            with WRITE_LOCK:
                self._push()
        except Exception as error:  # noqa: BLE001 - any failure must leave the push pending
            self.last_error = f"{type(error).__name__}: {error}"
            return False
        self._due_at = None
        self.last_error = None
        return True

    def start(self, interval: float = 1.0) -> threading.Thread:
        """Run tick() in a background thread for the life of the process."""

        def loop() -> None:
            while True:
                time.sleep(interval)
                self.tick()

        thread = threading.Thread(target=loop, name="app-db-pusher", daemon=True)
        thread.start()
        return thread
