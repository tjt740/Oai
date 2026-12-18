"""Small in-process change stream used to keep account pages in sync."""
from __future__ import annotations

from threading import Condition


class AccountEvents:
    def __init__(self) -> None:
        self._condition = Condition()
        self._revision = 0

    def snapshot(self) -> int:
        with self._condition:
            return self._revision

    def publish(self) -> int:
        """Notify every connected browser after a durable account change."""
        with self._condition:
            self._revision += 1
            self._condition.notify_all()
            return self._revision

    def wait_for_change(self, previous: int, timeout: float = 15) -> int:
        with self._condition:
            if self._revision == previous:
                self._condition.wait(timeout)
            return self._revision


account_events = AccountEvents()
