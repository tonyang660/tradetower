"""Request-local read deadline. Never applied to ingestion connections."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_deadline: ContextVar[float | None] = ContextVar("analytics_read_deadline", default=None)

class AnalyticsBudgetExceeded(Exception):
    pass

@contextmanager
def strategy_read_budget(seconds: float = 22):
    # Nested route budgets may shorten but never extend the outer read budget.
    deadline = monotonic() + seconds
    outer = _deadline.get()
    token = _deadline.set(min(deadline, outer) if outer is not None else deadline)
    try:
        yield
    finally:
        _deadline.reset(token)

def read_timeout_ms(statement_cap_ms: int = 8000) -> int | None:
    deadline = _deadline.get()
    if deadline is None:
        return None
    remaining = int((deadline - monotonic()) * 1000)
    if remaining <= 0:
        raise AnalyticsBudgetExceeded("analytics_request_budget_exhausted")
    return min(remaining, statement_cap_ms)

def prepare_analytics_read(cur, statement_cap_ms: int = 8000):
    timeout = read_timeout_ms(statement_cap_ms)
    if timeout is not None:
        cur.execute("SELECT set_config('statement_timeout', %s, false)", (str(timeout),))
