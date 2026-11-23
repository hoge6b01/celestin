"""Cooperative, per-check wall-time budget for exact arithmetic."""

from contextvars import ContextVar
from time import monotonic


class BudgetExceeded(Exception):
    pass


deadline: ContextVar[float | None] = ContextVar("answer_checker_deadline", default=None)


def check_budget() -> None:
    limit = deadline.get()
    if limit is not None and monotonic() >= limit:
        raise BudgetExceeded
