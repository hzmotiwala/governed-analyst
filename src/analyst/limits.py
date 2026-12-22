"""Limits that keep a public app from running up a bill."""

import datetime
from threading import Lock


class DailyBudget:
    """Counts spending and questions per day, for everyone using the app together.

    It lives in memory, so it resets if the app restarts. The spend limit on the
    API key itself is the backstop.
    """

    def __init__(self, dollars: float, questions: int):
        self.dollars = dollars
        self.questions = questions
        self._lock = Lock()
        self._day = None
        self._spent = 0.0
        self._asked = 0

    def try_start(self) -> bool:
        """Count one question. False if today's budget is used up."""
        with self._lock:
            today = datetime.datetime.now(datetime.UTC).date()
            if today != self._day:
                self._day, self._spent, self._asked = today, 0.0, 0
            if self._spent >= self.dollars or self._asked >= self.questions:
                return False
            self._asked += 1
            return True

    def add_cost(self, dollars: float) -> None:
        with self._lock:
            self._spent += dollars
